"""The video prompt written as a background job: the prompt and the lines of the scene's
dialogue are saved here, so closing the page loses nothing (LOR-19). Started by
`api/scenes.py` through `app.jobs`."""

from sqlalchemy.orm import Session

from app.jobs import Failed
from app.llm.calls import TextModel
from app.models import Chapter, Project, Scene
from app.scenes import service, video


def write(
    session: Session,
    scene_id: str,
    words: str,
    change: bool,
    said: str,
    reply: str,
    refs_changed: str,
) -> str:
    """A new prompt with the author's wishes in `words`, or the present one changed by them.
    Pictures the author chose meanwhile stay, and the dialogue says so with `refs_changed`."""
    scene = session.get(Scene, scene_id)
    if scene is None:
        raise Failed("scene_not_found")
    chapter = session.get(Chapter, scene.chapter_id)
    if chapter is None:
        raise Failed("chapter_not_found")
    if chapter.private:
        raise Failed("chapter_private")
    project = session.get(Project, scene.project_id)
    model = TextModel(session, project.id, "prompts")
    pictures = (list(scene.reference_ids), scene.references_chosen)
    ask = video.refine_prompt if change else video.video_prompt
    prompt, reference_ids = ask(session, model, project, scene, words)
    # The scene as it is by now: lines may have been added to its dialogue meanwhile.
    session.expire(scene)
    scene = session.get(Scene, scene_id)
    if scene is None:
        raise Failed("scene_not_found")
    scene.prompt = prompt
    lines = [{"role": "user", "kind": "text", "text": said}] if said else []
    lines.append({"role": "assistant", "kind": "prompt", "text": reply, "prompt": prompt})
    if (scene.reference_ids, scene.references_chosen) == pictures:
        scene.reference_ids = reference_ids
    elif refs_changed:
        lines.append({"role": "assistant", "kind": "text", "text": refs_changed})
    service.add_chat(scene, lines)
    session.commit()
    return scene.id
