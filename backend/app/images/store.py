"""Файлы и записи Image для карточек, сцен и иллюстраций.
Добавление и правки входят в транзакцию вызывающего кода. Удаление и замена
сами завершают её перед тем, как убрать старый файл.
"""

from pathlib import PurePath
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.images import angles
from app.images.styles import style_key
from app.models import Entity, Image, Project, new_id

if TYPE_CHECKING:
    from app.images.generate import GeneratedImage

MAX_IMAGE_BYTES = 25 * 1024 * 1024
EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


def sniff(data: bytes) -> str | None:
    """Определяет формат загрузки по содержимому."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _store(project: Project, data: bytes, mime: str) -> tuple[str, str]:
    """Записывает файл в папку проекта и возвращает его ключ и относительный путь."""
    image_id = new_id()
    relative = PurePath(project.id, "images", image_id + EXTENSIONS[mime]).as_posix()
    target = settings.files_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return image_id, relative


def add(
    session: Session,
    project: Project,
    data: bytes,
    mime: str,
    *,
    origin: str,
    style_key: str,
    **attributes,
) -> Image:
    """Сохраняет файл и добавляет картинку с её связями в текущую транзакцию."""
    # Некоторые провайдеры не указывают тип сгенерированного PNG.
    if origin == "generated" and mime not in EXTENSIONS:
        mime = "image/png"
    image_id, relative = _store(project, data, mime)
    image = Image(
        id=image_id,
        project_id=project.id,
        path=relative,
        mime=mime,
        origin=origin,
        style_key=style_key,
        **attributes,
    )
    session.add(image)
    return image


def delete(session: Session, image: Image) -> None:
    """Удаляет картинку только по явной команде пользователя."""
    path = (settings.files_dir / image.path).resolve()
    session.delete(image)
    session.commit()
    if path.is_relative_to(settings.files_dir.resolve()):
        path.unlink(missing_ok=True)


def replace(
    session: Session,
    project: Project,
    image: Image,
    result: "GeneratedImage",
    prompt: str,
    reference_ids: list[str],
) -> None:
    """Заменяет рисунок в прежней карточке, сохраняя ссылки из сцен."""
    mime = result.mime if result.mime in EXTENSIONS else "image/png"
    _, relative = _store(project, result.data, mime)
    old_path = (settings.files_dir / image.path).resolve()
    image.path = relative
    image.mime = mime
    image.origin = "generated"
    image.style_key = style_key(project)
    if prompt:
        # При правке по замечанию исходный промпт и референсы сохраняются.
        image.prompt = prompt
        image.reference_ids = reference_ids
    session.commit()
    if (
        old_path.is_relative_to(settings.files_dir.resolve())
        and old_path.name != PurePath(relative).name
    ):
        old_path.unlink(missing_ok=True)


class ImagePatch(BaseModel):
    """Изменяемые пользователем поля картинки."""

    is_main: bool | None = None
    angle: str | None = None
    variant: str | None = Field(default=None, max_length=40)
    look_label: str | None = Field(default=None, max_length=200)
    chapter_from_id: str | None = None
    chapter_to_id: str | None = None


def update(image: Image, patch: ImagePatch) -> None:
    """Изменяет только переданные поля картинки."""
    if patch.is_main is not None:
        image.is_main = patch.is_main and image.entity_id is not None
    if patch.angle is not None:
        image.angle = patch.angle
    if patch.variant is not None:
        image.variant = patch.variant
    if patch.look_label is not None:
        image.look_label = patch.look_label.strip()
    if patch.chapter_from_id is not None:
        image.chapter_from_id = patch.chapter_from_id
    if patch.chapter_to_id is not None:
        image.chapter_to_id = patch.chapter_to_id


def assign_first_style(session: Session, project: Project) -> None:
    """Загруженные до выбора стиля референсы получают первый выбранный стиль."""
    for image in session.scalars(
        select(Image).where(Image.project_id == project.id, Image.style_key == "")
    ):
        image.style_key = style_key(project)


def sync_variants(entity: Entity, keys: list[str], had_looks: bool) -> None:
    """Сохраняет рисунки убранных образов, а при первом выборе назначает образ."""
    for image in entity.images:
        if image.variant and image.variant not in keys:
            image.variant = ""
        if not had_looks and keys and image.is_main and not image.variant:
            image.variant = keys[0]


def sync_views(entity: Entity, keys: set[str]) -> None:
    """Отвязывает картинки от убранных ракурсов, не затрагивая встроенные."""
    for image in entity.images:
        if image.angle and image.angle not in keys and image.angle not in angles.ANGLES:
            image.angle = ""


def move_to_card(source: Entity, target: Entity) -> None:
    """При объединении переносит все картинки, сохраняя главные ракурсы итоговой карточки."""
    for image in list(source.images):
        image.entity = target
        image.is_main = False
