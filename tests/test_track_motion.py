"""Where a track goes between and beyond its keyframes: interpolation, optical flow and pose."""

from __future__ import annotations

import json

import pytest
import video_track_fixtures
from video_track_fixtures import FRAMES, _box, _kp_annotation

from visiofirm.annotypes.coordinates import points_of
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.inference.tracking.interpolation import interpolate
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.inference.tracking.poses import associate_poses
from visiofirm.schemas import TrackCreate
from visiofirm.services import video_tracks
from visiofirm.services.annotating import many
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.tracking.running import run_tracking

project_cache = video_track_fixtures.project_cache


# --------------------------------------------------------------- interpolation
def test_interpolation_keeps_track_ids_and_attributes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    for frame, activity in ((4, "Sitting"), (19, "Standing")):
        repo.annotations.replace(
            repo.videos.frame_image_id(video.video_id, frame),
            [_box(frame, track_id=track.id, attributes=json.dumps({"activity": activity}))],
            user_id=1,
        )
    run_tracking(
        repo,
        video,
        {
            4: [_box(4, track_id=track.id, attributes=json.dumps({"activity": "Sitting"}))],
            19: [_box(19, track_id=track.id, attributes=json.dumps({"activity": "Standing"}))],
        },
        FRAMES - 1,
        TrackSettings("interpolate"),
        JobHandle(Job("j", "track", "k")),
    )
    stored = {
        frame: group[0]
        for frame, group in repo.videos.annotations(video.video_id).items()
        if any(a.is_prediction for a in group)
    }
    assert sorted(stored) == list(range(5, 19))
    assert all(a.track_id == track.id for a in stored.values())
    assert all(a.origin == "tracker:interpolate" for a in stored.values())
    # Tracked frames inherit the per-frame values of the keyframe before them.
    assert {json.loads(a.attributes or "{}").get("activity") for a in stored.values()} == {"Sitting"}
    assert stored[12].box.x == pytest.approx(40 + 5 * 12, abs=0.01)
    many.clear(repo, AnnotationScope(video_id=video.video_id))


def test_keypoint_interpolation_rules() -> None:
    first = _kp_annotation(
        "person",
        [[10, 10, 2], [20, 20, 1], [30, 30, 0], [40, 40, 2]],
        track_id=7,
        attributes='{"activity":"Sitting"}',
    )
    second = _kp_annotation(
        "person",
        [[50, 10, 2], [20, 60, 1], [30, 30, 0], [0, 0, 0]],
        track_id=7,
        attributes='{"activity":"Standing"}',
    )
    # Same box centre-ish so match keeps them paired; geometry differs in joints.
    tracks = interpolate({0: [first], 4: [second]})
    middle = tracks[2][0]
    assert middle.kind is AnnotationKind.KEYPOINTS and middle.track_id == 7
    assert middle.attributes == '{"activity":"Sitting"}'
    pts = points_of(middle)
    assert pts[0][:2] == (30.0, 10.0) and pts[0][2] == 2
    assert pts[1][:2] == (20.0, 40.0) and pts[1][2] == 1, "occlusion follows the earlier keyframe"
    assert pts[2] == (0.0, 0.0, 0), "hidden in both keyframes stays hidden"
    assert pts[3][2] == 2 and pts[3][:2] == (40.0, 40.0), "visible only in the earlier keyframe holds it"
    assert middle.box is not None


# ---------------------------------------------------------------- optical flow
def _flow_keypoints(frame: int, *, track_id: int | None = None, attributes: str | None = None) -> Annotation:
    x = 12 + 4 * frame
    return _kp_annotation(
        "car",
        [[x + 5, 45, 2], [x + 28, 45, 2], [x + 5, 68, 1], [x + 28, 68, 0]],
        track_id=track_id,
        attributes=attributes,
    )


def test_flow_tracks_points_and_snaps_to_keyframes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    keyframes = {
        0: [_flow_keypoints(0, attributes='{"activity":"Sitting"}')],
        19: [_flow_keypoints(19)],
    }
    for frame, group in keyframes.items():
        repo.annotations.replace(repo.videos.frame_image_id(video.video_id, frame), list(group), user_id=1)
    outcome = run_tracking(
        repo,
        video,
        keyframes,
        19,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    assert outcome.frames == 18 and outcome.stored == 18
    frames = repo.videos.annotations(video.video_id)
    predictions = {
        n: next(a for a in group if a.is_prediction)
        for n, group in frames.items()
        if any(a.is_prediction for a in group)
    }
    assert sorted(predictions) == list(range(1, 19))
    assert all(a.origin == "tracker:flow" for a in predictions.values())
    track_ids = {a.track_id for a in predictions.values()}
    assert len(track_ids) == 1 and None not in track_ids
    assert {a.track_id for a in frames[0]} == track_ids, "keyframe rows are linked to the track"
    assert all(a.attributes == '{"activity":"Sitting"}' for a in predictions.values())
    middle = points_of(predictions[10])
    expected = 12 + 4 * 10
    assert abs(middle[0][0] - (expected + 5)) <= 2.5, middle
    assert abs(middle[1][0] - (expected + 28)) <= 2.5, middle
    assert middle[2][2] == 1, "occlusion follows the earlier keyframe"
    assert middle[3][2] == 0, "a joint hidden in both keyframes stays not visible"
    # The last predicted frame meets the landing keyframe closely.
    near_end = points_of(predictions[18])[0][0]
    assert abs(near_end - (12 + 4 * 18 + 5)) <= 4
    many.clear(repo, AnnotationScope(video_id=video.video_id))


def test_flow_snaps_to_the_landing_keyframe_and_spreads_drift_back(
    project_cache: ProjectRepository,
) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    landing = _flow_keypoints(10)
    shifted = [[p[0] + 6 if p[2] > 0 else p[0], p[1], p[2]] for p in points_of(landing)]
    keyframes = {0: [_flow_keypoints(0)], 10: [_kp_annotation("car", shifted)]}
    for frame, group in keyframes.items():
        repo.annotations.replace(repo.videos.frame_image_id(video.video_id, frame), list(group), user_id=1)
    run_tracking(
        repo,
        video,
        keyframes,
        10,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    group = repo.videos.annotations(video.video_id)
    pred1 = next(a for a in group[1] if a.is_prediction)
    pred9 = next(a for a in group[9] if a.is_prediction)
    truth1 = 12 + 4 * 1 + 5
    truth9 = 12 + 4 * 9 + 5
    drift1 = points_of(pred1)[0][0] - truth1
    drift9 = points_of(pred9)[0][0] - truth9
    assert 0.0 <= drift1 <= 2.0, drift1
    assert 4.0 <= drift9 <= 7.0, drift9
    many.clear(repo, AnnotationScope(video_id=video.video_id))


def test_flow_from_a_single_keyframe_runs_to_the_end(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    keyframes = {2: [_flow_keypoints(2)]}
    repo.annotations.replace(repo.videos.frame_image_id(video.video_id, 2), list(keyframes[2]), user_id=1)
    outcome = run_tracking(
        repo,
        video,
        keyframes,
        8,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    assert outcome.frames == 6 and outcome.stored == 6
    group = repo.videos.annotations(video.video_id)
    pred8 = next(a for a in group[8] if a.is_prediction)
    assert abs(points_of(pred8)[0][0] - (12 + 4 * 8 + 5)) <= 3
    many.clear(repo, AnnotationScope(video_id=video.video_id))


def test_flow_validates_seed_kind(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos.all()[0]
    with pytest.raises(ValidationFailed):
        run_tracking(
            repo,
            video,
            {0: [_box(0)]},
            5,
            TrackSettings(method="flow", kind="keypoints"),
        )


# ------------------------------------------------------------------------ pose
def test_pose_detections_associate_by_oks() -> None:
    person = [[100, 100, 2], [140, 100, 2], [100, 160, 2], [140, 160, 2]]
    reference_a = _kp_annotation("person", person)
    reference_b = _kp_annotation("person", [[x + 400, y, v] for x, y, v in person])
    near_a = _kp_annotation("person", [[x + 2, y + 1, v] for x, y, v in person])
    near_b = _kp_annotation("person", [[x + 402, y, v] for x, y, v in person])
    other = _kp_annotation("car", person)
    pairs = associate_poses({1: reference_a, 2: reference_b}, [near_b, near_a, other])
    by_track = {tid: det for tid, det in pairs}
    assert set(by_track) == {1, 2}
    assert json.loads(by_track[1].geometry)["points"][0][0] == 102.0
    assert json.loads(by_track[2].geometry)["points"][0][0] == 502.0
    assert other not in list(by_track.values())
