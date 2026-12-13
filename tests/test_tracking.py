"""Video tracking: interpolation, every OpenCV tracker offered, SAM 2.1.

The clip is synthetic so the truth is known: a patterned square travels a
curve over a textured, static background, below it a second object stands
still, and every frame's box is computed, not guessed.  The OpenCV and SAM tests measure mean IoU against it.
"""

from __future__ import annotations

import importlib.util
import math
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import ensure_organisation
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.jobs import Job, JobCancelled, JobHandle
from visiofirm.tracker import OPENCV_TRACKERS, TrackSettings, interpolate, lerp, match, run_tracking

cv2 = pytest.importorskip("cv2")

WIDTH, HEIGHT, FRAMES, SIDE = 320, 240, 40, 48
# The object that stands still, clear of the square's path.
BLOCK = BBox(60, 190, 40, 40)


def truth(n: int) -> BBox:
    """Where the square is on frame ``n``: a gentle arc left to right."""
    x = 30 + n * 5.5
    y = 90 + 40 * math.sin(n / FRAMES * math.pi)
    return BBox(round(x), round(y), SIDE, SIDE)


def write_clip(path: Path) -> None:
    rng = np.random.default_rng(7)
    background = cv2.GaussianBlur(rng.integers(60, 200, (HEIGHT, WIDTH, 3), dtype=np.uint8), (5, 5), 0)
    patch = np.zeros((SIDE, SIDE, 3), np.uint8)
    patch[:] = (40, 40, 220)
    patch[8:24, 8:24] = (240, 240, 40)
    patch[24:40, 24:40] = (30, 200, 30)
    x, y, w, h = (int(v) for v in BLOCK.xywh)
    background[y : y + h, x : x + w] = (200, 40, 200)
    background[y + 10 : y + 30, x + 10 : x + 30] = (250, 250, 250)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (WIDTH, HEIGHT))
    for n in range(FRAMES):
        image = background.copy()
        box = truth(n)
        image[int(box.y) : int(box.y) + SIDE, int(box.x) : int(box.x) + SIDE] = patch
        writer.write(image)
    writer.release()


@pytest.fixture(scope="module")
def clip(cache_dir: Path) -> tuple[ProjectRepository, VideoRecord]:
    repo = ProjectRepository.create(
        cache_dir / "tracking" / f"Track-{uuid.uuid4().hex[:8]}",
        name="Track",
        setup_type=SetupType.VIDEO_DETECTION,
        org_id=ensure_organisation(),
    )
    repo.add_classes(["square"])
    repo.videos_dir.mkdir(parents=True, exist_ok=True)
    path = repo.videos_dir / "square.mp4"
    write_clip(path)
    video_id = repo.add_video(
        VideoRecord(0, str(path.resolve()), "square.mp4", FRAMES / 25, 25.0, FRAMES, WIDTH, HEIGHT)
    )
    repo.register_frames(video_id, target_fps=25.0)
    return repo, repo.require_video(video_id)


def square(n: int, label: str = "square") -> Annotation:
    return Annotation(label=label, kind=AnnotationKind.RECT, box=truth(n))


def block() -> Annotation:
    return Annotation(label="block", kind=AnnotationKind.RECT, box=BLOCK)


def predictions(repo: ProjectRepository, video_id: int) -> dict[int, list[Annotation]]:
    return {
        n: [a for a in group if a.is_prediction]
        for n, group in repo.video_annotations(video_id).items()
        if any(a.is_prediction for a in group)
    }


def mean_iou(tracks: dict[int, list[Annotation]], frames: range) -> float:
    return sum(tracks[n][0].box.iou(truth(n)) if tracks.get(n) else 0.0 for n in frames) / len(frames)


# ------------------------------------------------------------ interpolation


def test_interpolation_is_exact_at_both_ends_and_linear_between() -> None:
    a = Annotation("car", AnnotationKind.RECT, BBox(0, 0, 10, 10))
    b = Annotation("car", AnnotationKind.RECT, BBox(100, 50, 30, 20))
    tracks = interpolate({10: [a], 20: [b]})
    assert sorted(tracks) == list(range(11, 20)), "only the frames strictly between the keyframes"
    assert tracks[11][0].box.xywh == pytest.approx((10, 5, 12, 11))
    assert tracks[15][0].box.xywh == pytest.approx((50, 25, 20, 15))
    assert tracks[19][0].box.xywh == pytest.approx((90, 45, 28, 19))


def test_interpolation_leaves_frames_outside_the_keyframes_alone() -> None:
    """Frames before the first keyframe were extrapolated, frames after it held."""
    a = Annotation("car", AnnotationKind.RECT, BBox(0, 0, 10, 10))
    tracks = interpolate({5: [a], 8: [a], 9: [a]})
    assert sorted(tracks) == [6, 7]


def test_interpolation_pairs_objects_by_label_not_order() -> None:
    car0 = Annotation("car", AnnotationKind.RECT, BBox(0, 0, 10, 10))
    person0 = Annotation("person", AnnotationKind.RECT, BBox(200, 0, 10, 10))
    car1 = Annotation("car", AnnotationKind.RECT, BBox(10, 0, 10, 10))
    person1 = Annotation("person", AnnotationKind.RECT, BBox(190, 0, 10, 10))
    middle = interpolate({0: [car0, person0], 2: [person1, car1]})[1]
    assert {a.label: a.box.x for a in middle} == {"car": 5, "person": 195}


def test_an_object_missing_from_one_keyframe_is_not_interpolated() -> None:
    car = Annotation("car", AnnotationKind.RECT, BBox(0, 0, 10, 10))
    dog = Annotation("dog", AnnotationKind.RECT, BBox(50, 50, 10, 10))
    assert [a.label for a in interpolate({0: [car, dog], 4: [car]})[2]] == ["car"]


def test_same_label_objects_pair_by_nearest_centre() -> None:
    left = Annotation("car", AnnotationKind.RECT, BBox(0, 0, 10, 10))
    right = Annotation("car", AnnotationKind.RECT, BBox(100, 0, 10, 10))
    moved_right = Annotation("car", AnnotationKind.RECT, BBox(104, 0, 10, 10))
    moved_left = Annotation("car", AnnotationKind.RECT, BBox(2, 0, 10, 10))
    assert match([left, right], [moved_right, moved_left]) == [(0, 1), (1, 0)]


def test_interpolation_run_stores_predictions_between_saved_keyframes(clip) -> None:
    repo, video = clip
    for n in (4, 20):
        repo.replace_annotations(repo.frame_image_id(video.video_id, n), [square(n)], user_id=1)
    handle = JobHandle(Job("j", "track", "k"))
    outcome = run_tracking(
        repo, video, {4: [square(4)], 20: [square(20)]}, 30, TrackSettings("interpolate"), handle
    )
    stored = predictions(repo, video.video_id)
    assert outcome.frames == 15 and outcome.stored == 15
    assert sorted(stored) == list(range(5, 20)), "keyframes keep their human boxes"
    assert {a.origin for group in stored.values() for a in group} == {"tracker:interpolate"}
    assert repo.video_annotations(video.video_id)[4][0].confidence is None
    repo.delete_annotations(video_id=video.video_id)


def test_interpolation_needs_two_keyframes(clip) -> None:
    repo, video = clip
    with pytest.raises(ValidationFailed):
        run_tracking(repo, video, {4: [square(4)]}, 30, TrackSettings("interpolate"))


def test_a_rerun_replaces_the_previous_tracks(clip) -> None:
    repo, video = clip
    run_tracking(repo, video, {0: [square(0)], 10: [square(10)]}, 30, TrackSettings("interpolate"))
    run_tracking(repo, video, {0: [square(0)], 6: [square(6)]}, 30, TrackSettings("interpolate"))
    tracks = predictions(repo, video.video_id)
    # Frame 6, a keyframe now, loses the first run's proposal; 7-9 are outside the rerun.
    assert sorted(tracks) == [1, 2, 3, 4, 5, 7, 8, 9]
    assert all(len(group) == 1 for group in tracks.values()), "no duplicates where the runs overlap"
    assert tracks[3][0].box.xywh == pytest.approx(lerp(truth(0), truth(6), 0.5).xywh)
    repo.delete_annotations(video_id=video.video_id)


def test_a_rerun_leaves_other_labels_proposals_alone(clip) -> None:
    """Tracking one object again must not wipe another's track over the same frames."""
    repo, video = clip
    run_tracking(repo, video, {0: [square(0)], 10: [square(10)]}, 30, TrackSettings("interpolate"))
    run_tracking(
        repo, video, {0: [square(0, "other")], 10: [square(10, "other")]}, 30, TrackSettings("interpolate")
    )
    tracks = predictions(repo, video.video_id)
    repo.delete_annotations(video_id=video.video_id)
    assert all(sorted(a.label for a in tracks[n]) == ["other", "square"] for n in range(1, 10))


# ------------------------------------------------------------------ OpenCV


def test_only_trackers_in_this_cv2_build_are_offered() -> None:
    assert "csrt" in OPENCV_TRACKERS
    for create in OPENCV_TRACKERS.values():
        assert create() is not None


def test_cancelling_stops_a_run_and_stores_nothing(clip) -> None:
    repo, video = clip
    handle = JobHandle(Job("j", "track", "k"))
    handle.job._cancel.set()
    with pytest.raises(JobCancelled):
        run_tracking(repo, video, {0: [square(0)]}, 30, TrackSettings("cv2"), handle)
    assert predictions(repo, video.video_id) == {}


def test_progress_is_reported_per_frame(clip) -> None:
    repo, video = clip
    seen: list[float] = []
    job = Job("j", "track", "k")
    handle = JobHandle(job, sync=lambda j: seen.append(j.progress))
    run_tracking(repo, video, {0: [square(0)]}, 10, TrackSettings("cv2", tracker_type="kcf"), handle)
    assert seen[0] == 0 and seen[-1] == 100 and seen == sorted(seen)
    repo.delete_annotations(video_id=video.video_id)


def test_tracking_starts_at_the_keyframe_not_the_range_start(clip) -> None:
    """The seed box was applied to the range's first frame wherever it was drawn."""
    repo, video = clip
    run_tracking(repo, video, {12: [square(12)]}, 24, TrackSettings("cv2", tracker_type="csrt"))
    tracks = predictions(repo, video.video_id)
    assert min(tracks) == 13
    assert mean_iou(tracks, range(13, 25)) > 0.7
    repo.delete_annotations(video_id=video.video_id)


@pytest.mark.parametrize("tracker_type", sorted(OPENCV_TRACKERS))
def test_a_box_too_small_to_follow_is_skipped_not_fatal(clip, tracker_type: str) -> None:
    """A handle dragged onto its opposite corner leaves a 1x1 box; CSRT crashed the run on it."""
    repo, video = clip
    speck = Annotation("square", AnnotationKind.RECT, BBox(5, 5, 1, 1))
    outcome = run_tracking(repo, video, {0: [speck, square(0)]}, 5, TrackSettings("cv2", tracker_type))
    assert outcome.frames == 5
    assert all(len(group) == 1 for group in predictions(repo, video.video_id).values())
    repo.delete_annotations(video_id=video.video_id)


def test_keyframes_pull_the_track_onto_each_one(clip) -> None:
    """With keyframes the track meets every one; drift is spread back over the segment."""
    repo, video = clip
    shifted = Annotation("square", AnnotationKind.RECT, BBox(truth(20).x + 10, truth(20).y, SIDE, SIDE))
    run_tracking(
        repo, video, {0: [square(0)], 20: [shifted]}, 20, TrackSettings("cv2", "csrt", use_keyframes=True)
    )
    tracks = predictions(repo, video.video_id)
    assert sorted(tracks) == list(range(1, 20))
    # Close to the moved keyframe at the end, close to the truth at the start.
    assert tracks[19][0].box.x == pytest.approx(truth(19).x + 9.5, abs=3)
    assert tracks[1][0].box.x == pytest.approx(truth(1).x, abs=3)
    repo.delete_annotations(video_id=video.video_id)


@pytest.mark.slow
@pytest.mark.parametrize("tracker_type", sorted(OPENCV_TRACKERS))
def test_every_opencv_tracker_follows_the_square(clip, tracker_type: str) -> None:
    repo, video = clip
    run_tracking(repo, video, {0: [square(0)]}, FRAMES - 1, TrackSettings("cv2", tracker_type=tracker_type))
    score = mean_iou(predictions(repo, video.video_id), range(1, FRAMES))
    repo.delete_annotations(video_id=video.video_id)
    print(f"{tracker_type}: mean IoU {score:.3f}")
    assert score > 0.5, f"{tracker_type} mean IoU {score:.3f}"


# ------------------------------------------------------------------ SAM 2.1


def _sam_cached() -> bool:
    if importlib.util.find_spec("transformers") is None:
        return False
    from huggingface_hub import try_to_load_from_cache

    return isinstance(try_to_load_from_cache("facebook/sam2.1-hiera-tiny", "config.json"), str)


@pytest.mark.slow
@pytest.mark.skipif(not _sam_cached(), reason="SAM 2.1 tiny is not in the Hugging Face cache")
def test_sam2_follows_the_square(clip) -> None:
    repo, video = clip
    run_tracking(repo, video, {0: [square(0)]}, FRAMES - 1, TrackSettings("sam2", device="cpu"))
    score = mean_iou(predictions(repo, video.video_id), range(1, FRAMES))
    repo.delete_annotations(video_id=video.video_id)
    print(f"sam2.1-tiny: mean IoU {score:.3f}")
    assert score > 0.8, f"SAM 2.1 mean IoU {score:.3f}"


def label_iou(
    tracks: dict[int, list[Annotation]], frames: Sequence[int], label: str, where: Callable[[int], BBox]
) -> float:
    """Mean IoU of one label's tracked box with where it truly is, over ``frames``."""
    boxes = {n: next((a.box for a in tracks.get(n, []) if a.label == label), None) for n in frames}
    return sum(box.iou(where(n)) if box else 0.0 for n, box in boxes.items()) / len(frames)


@pytest.mark.slow
@pytest.mark.skipif(not _sam_cached(), reason="SAM 2.1 tiny is not in the Hugging Face cache")
def test_sam2_follows_two_objects_prompted_on_one_frame(clip) -> None:
    """Each box went to SAM in its own call, and SAM kept only the last one's prompt.

    Every other object then had no conditioning frame and the run failed with
    "maskmem_features in conditioning outputs cannot be empty".
    """
    repo, video = clip
    run_tracking(repo, video, {5: [square(5), block()]}, 20, TrackSettings("sam2", device="cpu"))
    tracks = predictions(repo, video.video_id)
    repo.delete_annotations(video_id=video.video_id)
    assert label_iou(tracks, range(6, 21), "square", truth) > 0.8
    assert label_iou(tracks, range(6, 21), "block", lambda _: BLOCK) > 0.8


@pytest.mark.slow
@pytest.mark.skipif(not _sam_cached(), reason="SAM 2.1 tiny is not in the Hugging Face cache")
def test_sam2_retracks_with_later_and_earlier_keyframes(clip) -> None:
    """The run the report describes: track, add a box later, track again, then start earlier.

    Every keyframe in the range prompts SAM, and each run replaces the last
    one's proposals for those labels over the range instead of mixing with them.
    """
    repo, video = clip
    sam = TrackSettings("sam2", device="cpu")
    run_tracking(repo, video, {5: [square(5)]}, 25, sam)
    # A box on a later frame: the square corrected there, a new object started there.
    run_tracking(repo, video, {5: [square(5)], 15: [square(15), block()]}, 25, sam)
    tracks = predictions(repo, video.video_id)
    assert label_iou(tracks, [*range(6, 15), *range(16, 26)], "square", truth) > 0.8
    assert label_iou(tracks, range(16, 26), "block", lambda _: BLOCK) > 0.8
    assert not any(a.label == "block" for n in range(6, 15) for a in tracks.get(n, []))
    assert all(len(group) <= 2 for group in tracks.values()), "no proposals left over from the first run"
    # Started on an earlier frame: the square's keyframes still prompt it.
    run_tracking(repo, video, {2: [block()], 5: [square(5)], 15: [square(15), block()]}, 25, sam)
    tracks = predictions(repo, video.video_id)
    repo.delete_annotations(video_id=video.video_id)
    assert label_iou(tracks, [*range(6, 15), *range(16, 26)], "square", truth) > 0.8
    assert label_iou(tracks, [*range(3, 5), *range(6, 15), *range(16, 26)], "block", lambda _: BLOCK) > 0.8
    assert all(sorted(a.label for a in tracks[n]) == ["block", "square"] for n in range(16, 26))
