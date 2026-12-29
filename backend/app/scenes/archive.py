"""Scene and episode archives for a video service: the prompt, the pictures under readable
Latin names and a note saying which file is what. Used by api/scenes.py; slug() and
extension() also by scenes/export.py and scripts/check_book_names.py."""

import io
import json
import re
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Chapter, Episode, Image, Project, Scene
from app.scenes.episodes import episode_references
from app.scenes.references import references

_LATIN = dict(
    zip(
        "абвгдеёжзийклмнопрстуфхцчшщъыьэюяіўїє",
        [
            "a",
            "b",
            "v",
            "g",
            "d",
            "e",
            "yo",
            "zh",
            "z",
            "i",
            "y",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "r",
            "s",
            "t",
            "u",
            "f",
            "kh",
            "ts",
            "ch",
            "sh",
            "sch",
            "_",
            "y",
            "_",
            "e",
            "yu",
            "ya",
            "i",
            "u",
            "yi",
            "ye",
        ],
        strict=True,
    )
)


def slug(text: str) -> str:
    """File names in plain Latin: other services and scripts choke on Cyrillic paths."""
    latin = "".join(_LATIN.get(ch, ch) for ch in text.casefold())
    return re.sub(r"[^a-z0-9]+", "_", latin).strip("_")[:40] or "x"


def _scene_files(
    session: Session, project: Project, scene: Scene, bundle: zipfile.ZipFile, folder: str = ""
) -> list[str]:
    """The scene's prompt, first frame and references written under `folder`; returns the
    lines of the note saying which file is what."""
    chapter = session.get(Chapter, scene.chapter_id)
    refs = references(session, project, scene, chapter) if chapter else []
    frame = session.scalars(
        select(Image).where(Image.scene_id == scene.id).order_by(Image.created_at.desc())
    ).first()
    notes = [f"{folder}prompt.txt: the video prompt"]
    bundle.writestr(f"{folder}prompt.txt", scene.prompt)
    if frame is not None:
        name = f"{folder}frame{extension(frame)}"
        bundle.write(settings.files_dir / frame.path, name)
        notes.append(f"{name}: first frame of the scene (use as the start image)")
    for ref in refs:
        label = (
            slug(ref.image.look_label)
            if ref.role == "look"
            else "_".join(filter(None, ["main", ref.image.angle]))
        )
        name = f"{folder}ref{ref.number:02d}_{slug(ref.entity.name)}_{label}{extension(ref.image)}"
        bundle.write(settings.files_dir / ref.image.path, name)
        detail = f" ({ref.image.look_label})" if ref.role == "look" and ref.image.look_label else ""
        notes.append(f"{name}: reference {ref.number} - {ref.entity.name}, {ref.role}{detail}")
    return notes


def archive(session: Session, project: Project, scene: Scene) -> bytes:
    """Everything to take to a video service: the prompt, the pictures under readable
    names, and a note saying which picture is who."""
    chapter = session.get(Chapter, scene.chapter_id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_STORED
    ) as bundle:  # pictures are compressed already
        notes = [f"{project.title} - {chapter.title} - {scene.title}", ""]
        notes += _scene_files(session, project, scene, bundle)
        bundle.writestr("README.txt", "\n".join(notes))
    return buffer.getvalue()


def episode_archive(session: Session, project: Project, episode: Episode) -> bytes:
    """An episode for a video service (owner's notes 29.11, item 84): a folder per scene in
    order, each with its prompt and pictures, one video each; the episode's references,
    which go with every scene, in a folder of their own (the owner's choice)."""
    chapter = session.get(Chapter, episode.chapter_id)
    notes = [f"{project.title} - {chapter.title if chapter else ''} - {episode.title}", ""]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        for n, scene in enumerate(episode.scenes, 1):
            folder = f"scene_{n:02d}_{slug(scene.title)}/"
            notes.append(f"Scene {n}: {scene.title}")
            notes += _scene_files(session, project, scene, bundle, folder)
            # The shot plan of every scene (owner's notes 30.11, item 105).
            plan = (scene.shot_plan or {}).get("plan")
            if plan:
                bundle.writestr(
                    f"{folder}shot_plan.json", json.dumps(plan, ensure_ascii=False, indent=2)
                )
                notes.append(f"{folder}shot_plan.json: the shot plan of the scene")
            else:
                notes.append(f"{folder}: no shot plan (no text model, or a private chapter)")
            notes.append("")
        shared = episode_references(session, project, episode)
        if shared:
            notes.append("episode_references/: pictures for every scene of the episode")
        for n, image in enumerate(shared, 1):
            name = f"episode_references/ref{n:02d}{extension(image)}"
            bundle.write(settings.files_dir / image.path, name)
            who = f" - {image.entity.name}" if image.entity else ""
            notes.append(f"{name}: episode reference {n}{who}")
        bundle.writestr("README.txt", "\n".join(notes))
    return buffer.getvalue()


def extension(image: Image) -> str:
    """File extension for a picture by its mime type."""
    return {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(
        image.mime, ".png"
    )
