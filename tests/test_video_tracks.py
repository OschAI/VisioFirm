"""Persistent video tracks, per-track/per-frame attributes, video keypoints and exports."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import ensure_organisation

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.fields import parse_attribute_schema
from visiofirm.schemas import TrackAttributeSet, TrackCreate, TrackUpdate
from visiofirm.services import video_tracks
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.tracker import (
    TrackSettings,
    _kp_annotation,
    associate_poses,
    interpolate,
    run_tracking,
)

WIDTH, HEIGHT, FRAMES = 160, 120, 20
ATTRS = [
    {
        "key": "role",
        "type": "select",
        "options": ["Passenger", "Driver"],
        "scope": "track",
        "default": "Passenger",
    },
    {"key": "activity", "type": "select", "options": ["Sitting", "Standing", "Walking"], "scope": "frame"},
    {"key": "occluded", "type": "bool", "scope": "frame"},
]


def _write_clip(path: Path, *, pattern: bool = True) -> None:
    rng = np.random.default_rng(11)
    background = cv2.GaussianBlur(rng.integers(60, 190, (HEIGHT, WIDTH, 3), dtype=np.uint8), (5, 5), 0)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    patch = rng.integers(0, 255, (34, 34, 3), dtype=np.uint8) if pattern else None
    for n in range(FRAMES):
        image = background.copy()
        x = 12 + 4 * n
        if patch is not None:
            image[40:74, x : x + 34] = patch
        else:
            cv2.rectangle(image, (x, 40), (x + 34, 74), (30, 40, 220), -1)
        writer.write(image)
    writer.release()


def _repo(cache_dir: Path, *, setup: SetupType = SetupType.VIDEO_DETECTION) -> ProjectRepository:
    repo = ProjectRepository.create(
        cache_dir / f"tracks-{uuid.uuid4().hex[:8]}",
        name="Tracks",
        setup_type=setup,
        org_id=ensure_organisation(),
    )
    repo.add_classes(["car", "truck"])
    repo.set_class_schema("car", attributes=parse_attribute_schema(ATTRS, media="video"), skeleton=None)
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "clip.mp4"
    _write_clip(path)
    video_id = repo.add_video(
        VideoRecord(0, str(path.resolve()), "clip.mp4", FRAMES / 10, 10.0, FRAMES, WIDTH, HEIGHT)
    )
    repo.register_frames(video_id, target_fps=10.0)
    return repo


@pytest.fixture(scope="module")
def project_cache(cache_dir: Path) -> ProjectRepository:
    return _repo(cache_dir)


def _box(
    n: int, *, label: str = "car", track_id: int | None = None, attributes: str | None = None
) -> Annotation:
    return Annotation(
        label=label,
        kind=AnnotationKind.RECT,
        box=BBox(40 + 5 * n, 40, 30, 30),
        track_id=track_id,
        attributes=attributes,
    )


# ------------------------------------------------------------------ service


def test_track_crud_and_attribute_scopes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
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
    video = repo.videos()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    attrs = lambda activity: json.dumps({"activity": activity})  # noqa: E731
    for frame, activity in ((0, "Sitting"), (5, "Sitting"), (10, "Sitting"), (20, "Standing")):
        repo.replace_annotations(
            repo.frame_image_id(video.video_id, frame),
            [_box(frame, track_id=track.id, attributes=attrs(activity))],
            user_id=1,
        )

    def values() -> dict[int, str | None]:
        out = {}
        for frame, group in repo.video_annotations(video.video_id).items():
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
    assert repo.track(track.id).attributes == '{"role":"Driver"}'


def test_frame_save_moves_track_attributes_to_the_track(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    prepared = video_tracks.prepare_frame_annotations(
        repo,
        video,
        [
            Annotation(
                label="car",
                kind=AnnotationKind.RECT,
                box=BBox(1, 2, 3, 4),
                attributes='{"activity":"Sitting","role":"Driver"}',
                track_id=track.id,
            )
        ],
    )
    assert json.loads(prepared[0].attributes or "{}") == {"activity": "Sitting"}
    assert json.loads(repo.track(track.id).attributes or "{}") == {"role": "Driver"}
    with pytest.raises(ValidationFailed):
        video_tracks.prepare_frame_annotations(
            repo,
            video,
            [Annotation(label="truck", kind=AnnotationKind.RECT, box=BBox(1, 2, 3, 4), track_id=track.id)],
        )
    with pytest.raises(ValidationFailed):
        video_tracks.prepare_frame_annotations(
            repo,
            video,
            [
                Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 2, 3, 4), track_id=track.id),
                Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(5, 6, 7, 8), track_id=track.id),
            ],
        )
    bad_keyframes = {
        0: [Annotation(label="truck", kind=AnnotationKind.RECT, box=BBox(1, 2, 3, 4), track_id=track.id)]
    }
    with pytest.raises(ValidationFailed):
        video_tracks.ensure_keyframe_tracks(repo, video, bad_keyframes, created_by=1)


def test_ensure_tracks_merges_and_links_keyframes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
    first = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    second = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    for frame, tid in ((0, first.id), (12, second.id)):
        repo.replace_annotations(
            repo.frame_image_id(video.video_id, frame),
            [_box(frame, track_id=tid)],
            user_id=1,
        )
    keyframes = {0: [_box(0, track_id=first.id)], 12: [_box(12, track_id=second.id)]}
    linked = video_tracks.ensure_keyframe_tracks(repo, video, keyframes, created_by=1)
    assert linked[0][0].track_id == linked[12][0].track_id == first.id
    ids = {t.track_id for t in repo.tracks(video.video_id)}
    assert first.id in ids and second.id not in ids
    saved = repo.video_annotations(video.video_id)
    assert saved[0][0].track_id == first.id and saved[12][0].track_id == first.id
    repo.delete_annotations(video_id=video.video_id)


# --------------------------------------------------------------- interpolation


def test_interpolation_keeps_track_ids_and_attributes(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
    track = video_tracks.create_track(repo, video.video_id, TrackCreate(label="car"), user_id=1)
    for frame, activity in ((4, "Sitting"), (19, "Standing")):
        repo.replace_annotations(
            repo.frame_image_id(video.video_id, frame),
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
        for frame, group in repo.video_annotations(video.video_id).items()
        if any(a.is_prediction for a in group)
    }
    assert sorted(stored) == list(range(5, 19))
    assert all(a.track_id == track.id for a in stored.values())
    assert all(a.origin == "tracker:interpolate" for a in stored.values())
    # Tracked frames inherit the per-frame values of the keyframe before them.
    assert {json.loads(a.attributes or "{}").get("activity") for a in stored.values()} == {"Sitting"}
    assert stored[12].box.x == pytest.approx(40 + 5 * 12, abs=0.01)
    repo.delete_annotations(video_id=video.video_id)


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
    from visiofirm.annotypes.keypoints import points_of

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
    video = repo.videos()[0]
    keyframes = {
        0: [_flow_keypoints(0, attributes='{"activity":"Sitting"}')],
        19: [_flow_keypoints(19)],
    }
    for frame, group in keyframes.items():
        repo.replace_annotations(repo.frame_image_id(video.video_id, frame), list(group), user_id=1)
    outcome = run_tracking(
        repo,
        video,
        keyframes,
        19,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    assert outcome.frames == 18 and outcome.stored == 18
    frames = repo.video_annotations(video.video_id)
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
    from visiofirm.annotypes.keypoints import points_of

    middle = points_of(predictions[10])
    expected = 12 + 4 * 10
    assert abs(middle[0][0] - (expected + 5)) <= 2.5, middle
    assert abs(middle[1][0] - (expected + 28)) <= 2.5, middle
    assert middle[2][2] == 1, "occlusion follows the earlier keyframe"
    assert middle[3][2] == 0, "a joint hidden in both keyframes stays not visible"
    # The last predicted frame meets the landing keyframe closely.
    near_end = points_of(predictions[18])[0][0]
    assert abs(near_end - (12 + 4 * 18 + 5)) <= 4
    repo.delete_annotations(video_id=video.video_id)


def test_flow_snaps_to_the_landing_keyframe_and_spreads_drift_back(
    project_cache: ProjectRepository,
) -> None:
    from visiofirm.annotypes.keypoints import points_of

    repo = project_cache
    video = repo.videos()[0]
    landing = _flow_keypoints(10)
    shifted = [[p[0] + 6 if p[2] > 0 else p[0], p[1], p[2]] for p in points_of(landing)]
    keyframes = {0: [_flow_keypoints(0)], 10: [_kp_annotation("car", shifted)]}
    for frame, group in keyframes.items():
        repo.replace_annotations(repo.frame_image_id(video.video_id, frame), list(group), user_id=1)
    run_tracking(
        repo,
        video,
        keyframes,
        10,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    group = repo.video_annotations(video.video_id)
    pred1 = next(a for a in group[1] if a.is_prediction)
    pred9 = next(a for a in group[9] if a.is_prediction)
    truth1 = 12 + 4 * 1 + 5
    truth9 = 12 + 4 * 9 + 5
    drift1 = points_of(pred1)[0][0] - truth1
    drift9 = points_of(pred9)[0][0] - truth9
    assert 0.0 <= drift1 <= 2.0, drift1
    assert 4.0 <= drift9 <= 7.0, drift9
    repo.delete_annotations(video_id=video.video_id)


def test_flow_from_a_single_keyframe_runs_to_the_end(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
    keyframes = {2: [_flow_keypoints(2)]}
    repo.replace_annotations(repo.frame_image_id(video.video_id, 2), list(keyframes[2]), user_id=1)
    outcome = run_tracking(
        repo,
        video,
        keyframes,
        8,
        TrackSettings(method="flow", kind="keypoints"),
        JobHandle(Job("j", "track", "k")),
    )
    assert outcome.frames == 6 and outcome.stored == 6
    from visiofirm.annotypes.keypoints import points_of

    group = repo.video_annotations(video.video_id)
    pred8 = next(a for a in group[8] if a.is_prediction)
    assert abs(points_of(pred8)[0][0] - (12 + 4 * 8 + 5)) <= 3
    repo.delete_annotations(video_id=video.video_id)


def test_flow_validates_seed_kind(project_cache: ProjectRepository) -> None:
    repo = project_cache
    video = repo.videos()[0]
    with pytest.raises(ValidationFailed):
        run_tracking(
            repo,
            video,
            {0: [_box(0)]},
            5,
            TrackSettings(method="flow", kind="keypoints"),
        )


# ------------------------------------------------------------------------ pose


def test_pose_model_output_maps_joint_visibility() -> None:
    from visiofirm.tracker import _model_detections

    class _Array:
        def __init__(self, values):
            self.values = np.array(values, dtype=float)

        def cpu(self):
            return self

        def numpy(self):
            return self.values

    class _Boxes:
        xyxy = _Array([[10, 20, 70, 90]])
        cls = _Array([0])
        conf = _Array([0.9])

    class _Keypoints:
        data = _Array([[[10, 20, 0.9], [30, 40, 0.3], [50, 60, 0.05]]])

    class _Result:
        keypoints = _Keypoints()
        boxes = _Boxes()
        names = {0: "person"}

    detections = _model_detections(_Result(), {"person"}, None, {0: "person"})
    assert len(detections) == 1
    found = detections[0]
    assert found.label == "person" and found.confidence == 0.9
    assert found.box is not None and found.box.xywh == (10.0, 20.0, 60.0, 70.0)
    from visiofirm.annotypes.keypoints import points_of

    assert [(p[0], p[1], p[2]) for p in points_of(found)] == [
        (10.0, 20.0, 2),
        (30.0, 40.0, 1),
        (50.0, 60.0, 0),
    ]
    # A model class name outside the project falls back to the only class.
    assert _model_detections(_Result(), {"marker"}, "marker", {0: "person"})[0].label == "marker"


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


# -------------------------------------------------------------------- exports


def test_coco_video_and_mot_exports_carry_tracks_attributes_and_keypoints(
    cache_dir: Path, tmp_path: Path
) -> None:
    from visiofirm.exporter import VFExporter

    repo = _repo(cache_dir, setup=SetupType.VIDEO_KEYPOINTS)
    repo.add_classes(["person"])
    from visiofirm.skeletons import parse_skeleton

    repo.set_class_schema(
        "person",
        attributes=parse_attribute_schema(ATTRS, media="video"),
        skeleton=parse_skeleton("coco17"),
    )
    video = repo.videos()[0]
    track = repo.create_track(video.video_id, "person", attributes='{"role":"Driver"}', created_by=1)
    points = [[20 + i * 3, 30 + i * 2, 0 if i % 5 == 0 else 2] for i in range(17)]
    for frame, x in ((0, 0.0), (4, 20.0)):
        moved = [[20 + i * 3 + x, 30 + i * 2 + x, v] for i, (_, _, v) in enumerate(points)]
        repo.replace_annotations(
            repo.frame_image_id(video.video_id, frame),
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
    box_video = box_repo.videos()[0]
    box_track = box_repo.create_track(box_video.video_id, "car", created_by=1)
    for frame in (2, 3):
        box_repo.replace_annotations(
            box_repo.frame_image_id(box_video.video_id, frame),
            [_box(frame, track_id=box_track.track_id)],
            user_id=1,
        )
    mot = VFExporter(project=box_repo, path=str(tmp_path), format="MOT")._generate_export()
    with zipfile.ZipFile(io.BytesIO(mot.getvalue())) as archive:
        lines = archive.read("annotations/clip.mp4.txt").decode().splitlines()
    data = lines[1:]
    assert data and all(line.split(", ")[1] == str(box_track.track_id) for line in data), data


# ----------------------------------------------------------------------- API


@pytest.fixture(scope="module")
def api_client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    try:
        create_user("Track", "Api", "trackapi", "trackapi@test.local", "pw", "acme")
    except Exception:  # noqa: BLE001 - the row survives in a long-lived test cache
        pass
    key = generate_api_key(get_user_by_username("trackapi").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture(scope="module")
def api_project(api_client):
    from visiofirm.config import get_settings

    clip2 = Path(get_settings().tmp_dir) / f"track-api-box-{uuid.uuid4().hex[:6]}.mp4"
    _write_clip(clip2)
    data = clip2.read_bytes()
    upload = api_client.post("/uploads").json()["upload_id"]
    api_client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("clip.mp4", data)},
        data={"file_id": "v", "chunk_index": 0},
    )
    api_client.post(
        f"/uploads/{upload}/files",
        data={
            "file_id": "v",
            "filename": "clip.mp4",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
    made = api_client.post(
        "/projects",
        json={
            "name": f"TrackApi{uuid.uuid4().hex[:4]}",
            "setup_type": "Video Detection",
            "classes": ["car", "truck"],
            "upload_id": upload,
        },
    )
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    schema = api_client.put(
        f"/projects/{folder}/classes/car/schema",
        json={"attributes": ATTRS},
    )
    assert schema.status_code == 200, schema.text
    video_id = api_client.get(f"/projects/{folder}/videos").json()[0]["id"]

    # A Video Keypoints project with its own clip, a skeleton and attributes.
    upload = api_client.post("/uploads").json()["upload_id"]
    api_client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("pose.mp4", data)},
        data={"file_id": "p", "chunk_index": 0},
    )
    api_client.post(
        f"/uploads/{upload}/files",
        data={
            "file_id": "p",
            "filename": "pose.mp4",
            "total_chunks": 1,
            "checksum": hashlib.md5(data).hexdigest(),
        },
    )
    made = api_client.post(
        "/projects",
        json={
            "name": f"TrackPose{uuid.uuid4().hex[:4]}",
            "setup_type": "Video Keypoints",
            "classes": ["person"],
            "upload_id": upload,
        },
    )
    assert made.status_code == 201, made.text
    pose_folder = made.json()["name"]
    schema = api_client.put(
        f"/projects/{pose_folder}/classes/person/schema",
        json={"attributes": ATTRS, "skeleton": "coco17"},
    )
    assert schema.status_code == 200, schema.text
    pose_video = api_client.get(f"/projects/{pose_folder}/videos").json()[0]["id"]
    return {"folder": folder, "video_id": video_id, "pose_folder": pose_folder, "pose_video": pose_video}


def _wait_job(client, job: dict) -> dict:
    for _ in range(240):
        status = client.get(f"/jobs/{job['id']}", params={"wait": 1}).json()
        if status["state"] in ("completed", "failed", "cancelled"):
            return status
    raise AssertionError("job did not finish")


def test_api_tracks_and_per_frame_attributes(api_client, api_project):
    folder, video_id = api_project["folder"], api_project["video_id"]
    base = f"/projects/{folder}"
    created = api_client.post(
        f"{base}/videos/{video_id}/tracks",
        json={"label": "car", "attributes": {"role": "Driver"}},
    )
    assert created.status_code == 201, created.text
    track = created.json()
    assert track["label"] == "car" and track["attributes"] == {"role": "Driver"}

    # Frame saves keep the track id, move per-track values to the track and keep frame values.
    for frame, activity in ((0, "Sitting"), (10, "Sitting"), (19, "Standing")):
        saved = api_client.put(
            f"{base}/videos/{video_id}/frames/{frame}/annotations",
            json={
                "annotations": [
                    {
                        "label": "car",
                        "bbox": [40 + 5 * frame, 40, 30, 30],
                        "track_id": track["id"],
                        "attributes": {"activity": activity, "role": "Passenger"},
                    }
                ]
            },
        )
        assert saved.status_code == 200, saved.text
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["0"]["annotations"][0]["track_id"] == track["id"]
    assert every["0"]["annotations"][0]["attributes"] == {"activity": "Sitting"}
    tracks = api_client.get(f"{base}/videos/{video_id}/tracks").json()
    assert tracks[0]["attributes"] == {"role": "Passenger"}

    changed = api_client.patch(
        f"{base}/tracks/{track['id']}/attributes",
        json={"key": "activity", "value": "Walking", "from_frame": 10, "until": "next"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["frames"] == [10] and changed.json()["scope"] == "frame"
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["10"]["annotations"][0]["attributes"]["activity"] == "Walking"
    assert every["19"]["annotations"][0]["attributes"]["activity"] == "Standing"
    track_scope = api_client.patch(
        f"{base}/tracks/{track['id']}/attributes",
        json={"key": "role", "value": "Driver"},
    )
    assert track_scope.status_code == 200 and track_scope.json()["scope"] == "track"
    patched = api_client.patch(f"{base}/tracks/{track['id']}", json={"label": "truck"})
    assert patched.status_code == 200 and patched.json()["label"] == "truck"
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert every["0"]["annotations"][0]["label"] == "truck"
    restored_track = api_client.patch(
        f"{base}/tracks/{track['id']}", json={"label": "car", "attributes": {"role": "Driver"}}
    )
    assert restored_track.status_code == 200, restored_track.text
    assert restored_track.json()["attributes"] == {"role": "Driver"}
    # A later frame save sending only frame-scoped values does not reset the track's role.
    saved = api_client.put(
        f"{base}/videos/{video_id}/frames/5/annotations",
        json={
            "annotations": [
                {
                    "label": "car",
                    "bbox": [65, 40, 30, 30],
                    "track_id": track["id"],
                    "attributes": {"activity": "Sitting"},
                }
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    tracks = api_client.get(f"{base}/videos/{video_id}/tracks").json()
    assert next(t for t in tracks if t["id"] == track["id"])["attributes"] == {"role": "Driver"}
    # A tracked annotation cannot be relabelled one frame at a time.
    annotation = api_client.get(f"{base}/videos/{video_id}/annotations").json()["5"]["annotations"][0]
    relabel = api_client.patch(f"{base}/annotations/{annotation['id']}", json={"label": "truck"})
    assert relabel.status_code == 400 and "track" in relabel.json()["detail"].lower()


def test_api_keypoint_tracking_and_exports(api_client, api_project):
    folder, video_id = api_project["pose_folder"], api_project["pose_video"]
    base = f"/projects/{folder}"

    def frame_pose(frame: int) -> dict:
        x = 12 + 4 * frame
        points = [[x + 5 + (i % 5) * 6, 44 + (i // 5) * 6, 0 if i == 16 else 2] for i in range(17)]
        return {
            "label": "person",
            "keypoints": points,
            "attributes": {"activity": "Sitting"},
        }

    for frame in (0, 12):
        saved = api_client.put(
            f"{base}/videos/{video_id}/frames/{frame}/annotations",
            json={"annotations": [frame_pose(frame)]},
        )
        assert saved.status_code == 200, saved.text
    seeds = [{**frame_pose(n), "keyframe_frame": n} for n in (0, 12)]
    started = api_client.post(
        f"{base}/videos/{video_id}/tracking",
        json={
            "kind": "keypoints",
            "method": "flow",
            "start_frame": 0,
            "end_frame": 12,
            "annotations": seeds,
        },
    )
    assert started.status_code == 202, started.text
    done = _wait_job(api_client, started.json())
    assert done["state"] == "completed", done
    every = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    pred = every["6"]["predictions"][0]
    assert pred["type"] == "keypoints" and pred["origin"] == "tracker:flow"
    assert pred["track_id"] is not None and len(pred["keypoints"]) == 17
    assert pred["attributes"] == {"activity": "Sitting"}

    started = api_client.post(
        f"{base}/videos/{video_id}/tracking",
        json={
            "kind": "keypoints",
            "method": "interpolate",
            "start_frame": 0,
            "end_frame": 12,
            "annotations": seeds,
        },
    )
    assert started.status_code == 202, started.text
    assert _wait_job(api_client, started.json())["state"] == "completed"

    exported = api_client.post(f"{base}/exports", json={"format": "COCO_VIDEO"})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        coco = json.loads(archive.read("annotations/coco_video.json"))
    assert any("track_id" in a and "keypoints" in a for a in coco["annotations"])

    # Annotations survive the round trip on the keyframe and carry their track.
    again = api_client.get(f"{base}/videos/{video_id}/annotations").json()
    assert again["0"]["annotations"][0]["track_id"] is not None
