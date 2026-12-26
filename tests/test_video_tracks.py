"""Persistent video tracks, per-track and per-frame attributes, and their exports."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
import video_track_fixtures
from video_track_fixtures import ATTRS, _box, _kp_annotation, _repo

from visiofirm.core.fields import parse_attribute_schema
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.schemas import TrackAttributeSet, TrackCreate, TrackUpdate
from visiofirm.services import video_tracks
from visiofirm.services.annotating import many
from visiofirm.services.tracking.linking import ensure_keyframe_tracks

project_cache = video_track_fixtures.project_cache


# ------------------------------------------------------------------ service
def test_track_crud_and_attribute_scopes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    assert track.attributes == {"role": "Passenger"}, "track-scoped defaults apply"
    with pytest.raises(ValidationFailed):
        video_tracks.create_track(repo, video.video_id, TrackCreate(label="nope"))
    with pytest.raises(ValidationFailed):
        video_tracks.create_track(
            repo, video.video_id, TrackCreate(label="car", attributes={"activity": "Sitting"})
        )
    updated = video_tracks.update_track(repo, track.id, TrackUpdate(attributes={"role": "Driver"}))
    assert updated.attributes == {"role": "Driver"}
    renamed = video_tracks.update_track(repo, track.id, TrackUpdate(label="truck", attributes={}))
    assert renamed.label == "truck" and renamed.attributes == {}
    with pytest.raises(ValidationFailed):
        video_tracks.set_track_attribute(repo, track.id, TrackAttributeSet(key="role", value="Driver"))
    back = video_tracks.update_track(repo, track.id, TrackUpdate(label="car"))
    assert back.label == "car" and back.attributes == {"role": "Passenger"}
    result = video_tracks.set_track_attribute(repo, track.id, TrackAttributeSet(key="role", value="Driver"))
    assert result.scope == "track" and result.value == "Driver"
    assert video_tracks.list_tracks(repo, video.video_id)[0].attributes == {"role": "Driver"}


def test_per_frame_attribute_ranges(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    attrs = lambda activity: json.dumps({"activity": activity})  # noqa: E731
    for frame, activity in ((0, "Sitting"), (5, "Sitting"), (10, "Sitting"), (20, "Standing")):
        repo.annotations.replace(
            repo.videos.frame_image_id(video.video_id, frame),
            [_box(frame, track_id=track.id, attributes=attrs(activity))],
            user_id=1,
        )

    def values() -> dict[int, str | None]:
        out = {}
        for frame, group in repo.videos.annotations(video.video_id).items():
            if group:
                out[frame] = json.loads(group[0].attributes or "{}").get("activity")
        return out

    # Until the next change: from frame 10 to just before frame 20.
    out = video_tracks.set_track_attribute(
        repo, track.id, TrackAttributeSet(key="activity", value="Walking", from_frame=10, until="next")
    )
    assert out.frames == [10] and out.updated == 1
    assert values() == {0: "Sitting", 5: "Sitting", 10: "Walking", 20: "Standing"}
    # To the end.
    out = video_tracks.set_track_attribute(
        repo, track.id, TrackAttributeSet(key="activity", value="Walking", from_frame=5, until="end")
    )
    assert out.frames == [5, 10, 20]
    assert values() == {0: "Sitting", 5: "Walking", 10: "Walking", 20: "Walking"}
    # This frame only.
    out = video_tracks.set_track_attribute(
        repo, track.id, TrackAttributeSet(key="activity", value="Standing", from_frame=0, until="frame")
    )
    assert out.frames == [0]
    assert values()[0] == "Standing" and values()[5] == "Walking"
    # Clearing and a frame with no annotation of the track.
    out = video_tracks.set_track_attribute(
        repo, track.id, TrackAttributeSet(key="activity", value=None, from_frame=0, until="frame")
    )
    assert values()[0] is None
    with pytest.raises(ValidationFailed):
        video_tracks.set_track_attribute(
            repo, track.id, TrackAttributeSet(key="activity", value="Sitting", from_frame=9)
        )
    with pytest.raises(ValidationFailed):
        video_tracks.set_track_attribute(
            repo, track.id, TrackAttributeSet(key="unknown", value="x", from_frame=0)
        )
    # A per-track edit changes the track row, not the frame rows.
    out = video_tracks.set_track_attribute(repo, track.id, TrackAttributeSet(key="role", value="Driver"))
    assert out.scope == "track"
    assert repo.tracks.get(track.id).attributes == '{"role":"Driver"}'


def test_frame_save_moves_track_attributes_to_the_track(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)

    def prepared(*objects: Annotation) -> list[Annotation]:
        return video_tracks.prepare_frames(repo, video.video_id, {1: objects}, there=lambda _: {})[1]

    def drawn(label: str, attributes: str | None = None, x: float = 1) -> Annotation:
        box = BBox(x, 2, 3, 4)
        return Annotation(label, AnnotationKind.RECT, box=box, attributes=attributes, track_id=track.id)

    [stored] = prepared(drawn("car", '{"activity":"Sitting","role":"Driver"}'))
    assert json.loads(stored.attributes or "{}") == {"activity": "Sitting"}
    assert json.loads(repo.tracks.get(track.id).attributes or "{}") == {"role": "Driver"}
    with pytest.raises(ValidationFailed):
        prepared(drawn("truck"))
    with pytest.raises(ValidationFailed):
        prepared(drawn("car"), drawn("car", x=5))
    bad_keyframes = {
        0: [Annotation(label="truck", kind=AnnotationKind.RECT, box=BBox(1, 2, 3, 4), track_id=track.id)]
    }
    with pytest.raises(ValidationFailed):
        ensure_keyframe_tracks(repo, video, bad_keyframes, created_by=1)


def test_ensure_tracks_merges_and_links_keyframes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    first = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    second = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    for frame, tid in ((0, first.id), (12, second.id)):
        image_id = repo.videos.frame_image_id(video.video_id, frame)
        repo.annotations.replace(image_id, [_box(frame, track_id=tid)], user_id=1)
    keyframes = {0: [_box(0, track_id=first.id)], 12: [_box(12, track_id=second.id)]}
    linked = ensure_keyframe_tracks(repo, video, keyframes, created_by=1)
    assert linked[0][0].track_id == linked[12][0].track_id == first.id
    ids = {t.track_id for t in repo.tracks.of_video(video.video_id)}
    assert first.id in ids and second.id not in ids
    saved = repo.videos.annotations(video.video_id)
    assert saved[0][0].track_id == first.id and saved[12][0].track_id == first.id
    many.clear(repo, AnnotationScope(video_id=video.video_id))


# -------------------------------------------------------------------- exports
def test_coco_video_and_mot_exports_carry_tracks_attributes_and_keypoints(
    cache_dir: Path, tmp_path: Path
) -> None:
    from visiofirm.exporter import VFExporter

    repo = _repo(cache_dir, setup=SetupType.VIDEO_KEYPOINTS)
    repo.classes.add(["person"])
    from visiofirm.core.skeletons import parse_skeleton

    repo.classes.set_schema(
        "person",
        attributes=parse_attribute_schema(ATTRS, media="video"),
        skeleton=parse_skeleton("coco17"),
    )
    video = repo.videos.all()[0]
    track = repo.tracks.create(video.video_id, "person", attributes='{"role":"Driver"}', created_by=1)
    points = [[20 + i * 3, 30 + i * 2, 0 if i % 5 == 0 else 2] for i in range(17)]
    for frame, x in ((0, 0.0), (4, 20.0)):
        moved = [[20 + i * 3 + x, 30 + i * 2 + x, v] for i, (_, _, v) in enumerate(points)]
        repo.annotations.replace(
            repo.videos.frame_image_id(video.video_id, frame),
            [
                _kp_annotation(
                    "person",
                    moved,
                    track_id=track.track_id,
                    attributes='{"activity":"Sitting"}',
                )
            ],
            user_id=1,
        )
    payload = VFExporter(project=repo, path=str(tmp_path), format="COCO_VIDEO")._generate_export()
    with zipfile.ZipFile(io.BytesIO(payload.getvalue())) as archive:
        coco = json.loads(archive.read("annotations/coco_video.json"))
    person_category = next(c for c in coco["categories"] if c["name"] == "person")
    assert person_category["keypoints"][0] == "nose"
    assert len(person_category["skeleton"]) == 19
    entry = coco["annotations"][0]
    assert entry["track_id"] == track.track_id
    assert entry["attributes"] == {"role": "Driver", "activity": "Sitting"}
    assert len(entry["keypoints"]) == 51 and entry["num_keypoints"] == 13
    assert entry["bbox"] is not None

    # MOT with real track ids: boxes project with the same track.
    box_repo = _repo(cache_dir, setup=SetupType.VIDEO_DETECTION)
    box_video = box_repo.videos.all()[0]
    box_track = box_repo.tracks.create(box_video.video_id, "car", created_by=1)
    for frame in (2, 3):
        box_repo.annotations.replace(
            box_repo.videos.frame_image_id(box_video.video_id, frame),
            [_box(frame, track_id=box_track.track_id)],
            user_id=1,
        )
    mot = VFExporter(project=box_repo, path=str(tmp_path), format="MOT")._generate_export()
    with zipfile.ZipFile(io.BytesIO(mot.getvalue())) as archive:
        lines = archive.read("annotations/clip.mp4.txt").decode().splitlines()
    data = lines[1:]
    assert data and all(line.split(", ")[1] == str(box_track.track_id) for line in data), data
