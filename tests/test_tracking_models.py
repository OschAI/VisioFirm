"""Tracking with a model: what a pose model finds becomes, and what one that fails says."""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np
import pytest
from conftest import ensure_organisation

from visiofirm.annotypes.coordinates import points_of
from visiofirm.annotypes.keypoints import box_of_joints
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import ModelUnavailable, OutOfGpuMemory, ValidationFailed
from visiofirm.inference.detection import Found
from visiofirm.inference.tracking.kinds import Joint, pose
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.inference.tracking.opencv import OPENCV_TRACKERS
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.tracking.running import run_tracking

WIDTH, HEIGHT = 160, 120


def _joints(label: str, joints: list[Joint], **of_track: object) -> Annotation:
    return replace(pose(label, joints, box_of_joints(joints)), **of_track)


def test_pose_model_output_maps_joint_visibility() -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.tracking.pose import PoseTracker

    class Model:
        """Finds the same person in every frame, a little further each time."""

        weights, task = "fake-pose.pt", "pose"

        def objects(self, image: np.ndarray, naming) -> list[Found]:
            called = naming(["person"])
            by = float(image[0, 0, 0])
            joints = ((10 + by, 20.0, 0.9), (30 + by, 40.0, 0.3), (50 + by, 60.0, 0.05))
            found = Found("person", 0.9, BBox(10 + by, 20, 60, 70), joints=joints)
            return [replace(found, label=label) for label in called.values()]

    frames = [(n, np.full((4, 4, 3), n, np.uint8)) for n in range(4, 7)]
    # A model class name outside the project falls back to the only class.
    for label in ("person", "marker"):
        drawn = _joints(label, [(14, 20, 2), (34, 40, 2), (54, 60, 2)], track_id=5, attributes="{}")
        found = PoseTracker(Model()).follow(frames, {4: [drawn]}, (WIDTH, HEIGHT))
        assert sorted(found) == [5, 6]
        [last] = found[6]
        assert (last.label, last.track_id, last.confidence) == (label, 5, 1.0)
        assert last.box is not None and last.box.xywh == (16.0, 20.0, 60.0, 70.0)
        assert points_of(last) == [(16.0, 20.0, 2), (36.0, 40.0, 1), (56.0, 60.0, 0)]
    # Of two classes it can't tell which is meant.
    two = {4: [drawn, _joints("car", [(1, 1, 2)], track_id=6)]}
    assert PoseTracker(Model()).follow(frames, two, (WIDTH, HEIGHT)) == {}


def test_a_tracking_model_that_fails_is_named_and_let_go(
    cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.failures import running
    from visiofirm.inference.tracking import sam2

    closed: list[bool] = []

    class Model:
        def __init__(self, weights: str, *, device: str) -> None:
            if device == "cpu":
                raise OSError("We couldn't connect to 'https://huggingface.co'")

        def session(self) -> None: ...

        def masks(self, *_: object) -> list[np.ndarray]:
            with running("SAM 2.1"):
                raise RuntimeError("MPS backend out of memory (MPS allocated: 17.9 GB)")

        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(sam2, "Sam2Video", Model)
    monkeypatch.setattr(
        "visiofirm.services.tracking.running.placed", lambda device: device
    )  # as on a Mac with a GPU
    repo = ProjectRepository.create(
        cache_dir / "tracking-models",
        name="T",
        setup_type=SetupType.VIDEO_DETECTION,
        org_id=ensure_organisation(),
    )
    path = cache_dir / "tracking-models.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    for _ in range(8):
        writer.write(np.zeros((HEIGHT, WIDTH, 3), np.uint8))
    writer.release()
    video_id = repo.videos.add(VideoRecord(0, str(path), path.name, 0.8, 10.0, 8, WIDTH, HEIGHT))
    repo.videos.register_frames(video_id, target_fps=10.0)
    video = repo.videos.get(video_id)
    box = Annotation("car", AnnotationKind.RECT, box=BBox(40, 40, 30, 30))
    for device, error in (("cpu", ModelUnavailable), ("mps", OutOfGpuMemory)):
        with pytest.raises(error):
            run_tracking(repo, video, {0: [box]}, 5, TrackSettings(method="sam2", device=device))
    assert closed == [True]


def test_a_weight_that_finds_no_poses_is_refused() -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.tracking.pose import PoseTracker

    class Model:
        weights, task = "yolo26n.pt", "detect"

    with pytest.raises(ValidationFailed, match="finds no poses"):
        PoseTracker(Model())


def test_what_a_later_keyframe_says_of_a_track_wins() -> None:
    pytest.importorskip("torch", reason="needs the inference extra")
    from visiofirm.inference.tracking.pose import PoseTracker

    joints = [(10.0, 20.0, 2), (30.0, 40.0, 2)]

    class Model:
        weights, task = "fake-pose.pt", "pose"

        def objects(self, image: np.ndarray, naming) -> list[Found]:
            sure = tuple((x, y, 0.9) for x, y, _ in joints)
            return [Found("person", 0.9, BBox(10, 20, 20, 20), joints=sure)]

    first, later = (_joints("person", joints, track_id=5, attributes=said) for said in ('{"a":1}', '{"a":2}'))
    frames = [(n, np.zeros((4, 4, 3), np.uint8)) for n in range(5)]
    found = PoseTracker(Model()).follow(frames, {0: [first], 2: [later]}, (WIDTH, HEIGHT))
    assert {n: group[0].attributes for n, group in found.items()} == {
        1: '{"a":1}',
        3: '{"a":2}',
        4: '{"a":2}',
    }


@pytest.fixture
def clip(cache_dir: Path) -> tuple[ProjectRepository, VideoRecord]:
    name = f"edges-{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        cache_dir / name, name=name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    path = cache_dir / f"{name}.mp4"
    noise = np.random.default_rng(3).integers(0, 255, (HEIGHT, WIDTH, 3), np.uint8)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    for _ in range(5):
        writer.write(noise)
    writer.release()
    video_id = repo.videos.add(VideoRecord(0, str(path), path.name, 0.5, 10.0, 5, WIDTH, HEIGHT))
    repo.videos.register_frames(video_id, target_fps=10.0)
    return repo, repo.videos.get(video_id)


class _Started:
    """A tracker that says what it is started with, and stays there."""

    boxes: ClassVar[list[tuple[int, ...]]] = []

    def init(self, _image: np.ndarray, box: tuple[int, int, int, int]) -> None:
        self.boxes.append(box)

    def update(self, _image: np.ndarray) -> tuple[bool, tuple[int, ...]]:
        return True, self.boxes[-1]


@pytest.mark.parametrize(
    ("drawn", "started"),
    [
        ((100, 20, 90, 60), (100, 20, 60, 60)),
        ((-15, -10, 60, 50), (0, 0, 45, 40)),
        ((10.6, 20, 149.5, 60), (11, 20, 149, 60)),
    ],
)
def test_a_box_beyond_the_picture_is_cut_before_it_is_tracked(clip, monkeypatch, drawn, started) -> None:
    """MIL takes gigabytes for one that is not, and the server is killed."""
    repo, video = clip
    _Started.boxes = []
    monkeypatch.setitem(OPENCV_TRACKERS, "mil", _Started)
    keyframes = {0: [Annotation("car", AnnotationKind.RECT, box=BBox(*drawn))]}
    run_tracking(repo, video, keyframes, 4, TrackSettings(method="cv2", tracker_type="mil"))
    assert _Started.boxes == [started]


@pytest.mark.parametrize("method", ["cv2", "sam2"])
def test_a_box_outside_the_picture_is_refused_by_name(clip, method) -> None:
    repo, video = clip
    keyframes = {2: [Annotation("car", AnnotationKind.RECT, box=BBox(WIDTH + 5, 20, 40, 40))]}
    with pytest.raises(ValidationFailed, match="'car' on frame 2 lies outside the picture"):
        run_tracking(repo, video, keyframes, 4, TrackSettings(method=method))
    assert not repo.tracks.of_video(video.video_id)


def test_a_video_that_ends_early_says_so(clip) -> None:
    repo, video = clip
    longer = replace(video, frame_count=9)
    job = Job("t", "track", "t")
    keyframes = {0: [Annotation("car", AnnotationKind.RECT, box=BBox(20, 20, 40, 40))]}
    run_tracking(repo, longer, keyframes, 8, TrackSettings(method="cv2", tracker_type="kcf"), JobHandle(job))
    assert job.detail == "The video ended at frame 5 of 8"


def test_frames_are_resized_on_the_cpu_whatever_the_model_runs_on() -> None:
    """Metal rounds a resized picture otherwise: objects tracked on it were up to 33 pixels off."""
    pytest.importorskip("torch", reason="needs the inference extra")
    import torch

    from visiofirm.inference.device import DevicePolicy
    from visiofirm.inference.tracking.sam2 import Sam2Video

    asked: list[dict[str, object]] = []
    seen_by_model: list[torch.Tensor] = []

    def processor(**options: object) -> dict[str, torch.Tensor]:
        asked.append(options)
        return {"pixel_values": torch.zeros(1, 3, 8, 8), "original_sizes": torch.tensor([[4, 4]])}

    processor.add_inputs_to_inference_session = lambda **_: None
    model = Sam2Video.__new__(Sam2Video)
    # "meta" stands for a GPU on every machine: a tensor there says so.
    model.policy = DevicePolicy("meta", None, "a stand-in")
    model._processor, model._model = (
        processor,
        lambda *, inference_session, frame: seen_by_model.append(frame),
    )
    prompt = Annotation("car", AnnotationKind.RECT, box=BBox(0, 0, 2, 2))
    model.masks(None, np.zeros((4, 4, 3), np.uint8), 0, [prompt], [0])
    assert "device" not in asked[0]
    assert [frame.device.type for frame in seen_by_model] == ["meta"]
