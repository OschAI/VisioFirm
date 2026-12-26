"""An object stored with another class than its track, as older versions could: its frame can still be saved."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from conftest import ensure_organisation
from sqlalchemy import update

from visiofirm.api.v1.tracking import track_objects
from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import video_track
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import AnnotationIn
from visiofirm.schemas.classes import ClassSchemaIn
from visiofirm.schemas.tracks import TrackRequest
from visiofirm.services import class_schema
from visiofirm.services.annotating import parsing, saving, single


@pytest.fixture
def clip(tmp_path: Path) -> ProjectRepository:
    """A car on frame 0 whose track is a bus; a car's plate belongs to its track, and so does a bus's line."""
    folder = tmp_path / f"Other{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    made.classes.add(["car", "bus"])
    for name, key in (("car", "plate"), ("bus", "line")):
        own = AttributeDef(key=key, type="text", scope="track")
        class_schema.set_class_schema(made, name, ClassSchemaIn(attributes=[own]))
    video_id = made.videos.add(VideoRecord(0, str(made.videos_dir / "c.mp4"), "c.mp4", 1.0, 5.0, 5, 64, 48))
    assert video_id is not None
    track = made.tracks.create(video_id, "car", attributes='{"line":"12"}').track_id
    made.annotations.replace(made.videos.frame_image_id(video_id, 0), [_car(track)], user_id=None)
    with transaction() as conn:
        conn.execute(update(video_track).where(video_track.c.id == track).values(label="bus"))
    return made


def _car(track: int) -> Annotation:
    return Annotation("car", AnnotationKind.RECT, box=BBox(1, 1, 5, 5), track_id=track)


def _sent(annotation: Annotation) -> AnnotationIn:
    assert annotation.box is not None
    return AnnotationIn(
        label=annotation.label,
        bbox=list(annotation.box.xywh),
        track_id=annotation.track_id,
        confidence=annotation.confidence,
        attributes=json.loads(annotation.attributes) if annotation.attributes else None,
    )


def _frame(repo: ProjectRepository, image_id: int, drawn: list[Annotation]) -> object:
    video_id = repo.videos.of_image(image_id)
    assert video_id is not None
    parsed = parsing.parse(repo, map(_sent, drawn))
    return saving.save_frame(repo, video_id, 0, parsed, user_id=None)


def _image(repo: ProjectRepository, image_id: int, drawn: list[Annotation]) -> object:
    parsed = parsing.parse(repo, map(_sent, drawn))
    return saving.save_annotations(repo, image_id, parsed, mark_reviewed=False)


def test_nothing_is_followed_with_another_class_than_its_track(clip: ProjectRepository) -> None:
    """Refused at once, not by the job."""
    video_id = clip.videos.all()[0].video_id
    [track] = clip.tracks.of_video(video_id)
    seed = AnnotationIn(label="car", bbox=[1, 1, 5, 5], track_id=track.track_id)
    body = TrackRequest(start_frame=0, end_frame=3, annotations=[seed])
    # Its person and its jobs are not asked for before the refusal.
    with pytest.raises(ValidationFailed, match="belongs to another class"):
        track_objects(clip.project.info().name, video_id, body, Mock(), clip, Mock(spec=[]))


Save = Callable[[ProjectRepository, int, list[Annotation]], object]


@pytest.mark.parametrize("save", [_frame, _image])
def test_the_frame_can_be_saved_with_what_it_has(clip: ProjectRepository, save: Save) -> None:
    image_id = clip.images.all()[0].image_id
    [there] = clip.annotations.of_image(image_id)
    track = there.track_id
    assert track is not None
    moved = replace(there, box=BBox(9, 9, 5, 5))
    new = Annotation("bus", AnnotationKind.RECT, box=BBox(20, 20, 5, 5))
    save(clip, image_id, [moved, new])
    stored = {a.label: a for a in clip.annotations.of_image(image_id)}
    assert stored["car"].track_id == track and stored["car"].box == moved.box
    assert stored["bus"].track_id is None
    assert clip.tracks.get(track).attributes == '{"line":"12"}'


@pytest.mark.parametrize("save", [_frame, _image])
def test_a_new_one_is_refused_by_name(clip: ProjectRepository, save: Save) -> None:
    image_id = clip.images.all()[0].image_id
    [there] = clip.annotations.of_image(image_id)
    assert there.track_id is not None
    clip.annotations.replace(image_id, [], user_id=None)
    with pytest.raises(ValidationFailed) as refused:
        save(clip, image_id, [_car(there.track_id)])
    assert str(refused.value) == (
        f"The 'car' object names track {there.track_id}, which belongs to another class by now: 'bus'"
    )


@pytest.mark.parametrize("save", [_frame, _image])
def test_its_values_stay_off_that_track(clip: ProjectRepository, save: Save) -> None:
    """They are a car's, and the track is a bus."""
    image_id = clip.images.all()[0].image_id
    [there] = clip.annotations.of_image(image_id)
    assert there.track_id is not None
    save(clip, image_id, [replace(there, attributes='{"plate":"A"}')])
    [stored] = clip.annotations.of_image(image_id)
    assert (stored.track_id, stored.attributes) == (there.track_id, '{"plate":"A"}')
    assert clip.tracks.get(there.track_id).attributes == '{"line":"12"}'


def test_one_object_can_be_patched(clip: ProjectRepository) -> None:
    [there] = clip.annotations.of_image(clip.images.all()[0].image_id)
    assert there.annotation_id is not None
    done = single.patch_annotation(clip, there.annotation_id, {"bbox": [9, 9, 5, 5]})
    assert done.track_id == there.track_id and done.box == BBox(9, 9, 5, 5)
    done = single.patch_annotation(clip, there.annotation_id, {"label": "bus"})
    assert done.track_id == there.track_id and done.label == "bus"
    with pytest.raises(ValidationFailed, match="another class"):
        single.patch_annotation(clip, there.annotation_id, {"label": "car"})
