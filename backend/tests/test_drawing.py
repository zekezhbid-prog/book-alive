"""`images/drawing.plan` on its own, without the routes: which view is drawn next and
which pictures go to the image model as references."""

from datetime import UTC, datetime, timedelta

import pytest

from app.images import angles, drawing
from app.models import KIND_CHARACTER, KIND_LOCATION, Entity, Image, Project

START = datetime(2026, 10, 14, tzinfo=UTC)


class Lookup:
    """Stands in for the session: `plan` only looks pictures up by id."""

    def __init__(self, *images: Image):
        self.images = {i.id: i for i in images}

    def get(self, _model, image_id):
        return self.images.get(image_id)


def picture(n: int, angle: str, *, main=True, style="anime", variant="", project="p1") -> Image:
    return Image(
        id=f"img{n}",
        project_id=project,
        angle=angle,
        is_main=main,
        style_key=style,
        variant=variant,
        created_at=START + timedelta(minutes=n),
    )


def project() -> Project:
    return Project(id="p1", style_id="anime", chapters=[])


def test_first_main_picture_starts_from_nothing():
    hero = Entity(kind=KIND_CHARACTER, images=[])
    result = drawing.plan(Lookup(), project(), hero)
    assert result.angle == "face_front"
    assert result.references == []
    assert result.chapters is None


def test_next_view_is_drawn_from_main_pictures_of_the_current_style():
    face = picture(1, "face_front")
    old_style = picture(2, "full_front", style="cinematic")
    draft = picture(3, "face_profile", main=False)
    hero = Entity(kind=KIND_CHARACTER, images=[face, old_style, draft])
    result = drawing.plan(Lookup(), project(), hero)
    assert result.angle == "full_front"
    assert result.references == [face]


def test_user_samples_go_first_and_skipped_pictures_are_left_out():
    mains = [picture(n, a) for n, a in enumerate(("face_front", "full_front", "face_profile"))]
    sample = picture(9, "", main=False)
    hero = Entity(kind=KIND_CHARACTER, images=mains)
    result = drawing.plan(
        Lookup(sample), project(), hero, reference_ids=[sample.id], skip_ids=[mains[0].id]
    )
    assert result.references == [sample, mains[1], mains[2]]
    assert len(result.references) <= angles.DRAWING_LIMIT


def test_a_picture_of_another_project_is_refused():
    stranger = picture(1, "", project="p2")
    hero = Entity(kind=KIND_CHARACTER, images=[])
    with pytest.raises(drawing.DrawingRefused) as refused:
        drawing.plan(Lookup(stranger), project(), hero, reference_ids=[stranger.id])
    assert refused.value.code == "image_not_found"


def test_views_are_checked_by_kind():
    hero = Entity(kind=KIND_CHARACTER, images=[])
    with pytest.raises(drawing.DrawingRefused, match="bad_angle"):
        drawing.plan(Lookup(), project(), hero, angle="aerial")
    place = Entity(kind=KIND_LOCATION, images=[], views=[{"key": "aerial", "framing": "x"}])
    assert drawing.plan(Lookup(), project(), place, angle="aerial").angle == "aerial"
    with pytest.raises(drawing.DrawingRefused, match="bad_angle"):
        drawing.plan(Lookup(), project(), place, angle="face_front")


def test_a_new_look_starts_from_the_face_of_another_human_look():
    face = picture(1, "face_front", variant="young")
    hero = Entity(
        kind=KIND_CHARACTER,
        images=[face],
        variants=[{"key": "young"}, {"key": "old"}, {"key": "wolf", "shape": "beast"}],
    )
    assert drawing.plan(Lookup(), project(), hero, variant_key="old").references == [face]
    assert drawing.plan(Lookup(), project(), hero, variant_key="wolf").references == []
    with pytest.raises(drawing.DrawingRefused, match="variant_not_found"):
        drawing.plan(Lookup(), project(), hero, variant_key="missing")
