"""A tracking run: from a person's keyframes to stored predictions."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm import events
from visiofirm.core import actor
from visiofirm.db.annotation_scope import AnnotationScope
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.inference.boxes import cut
from visiofirm.inference.failures import loading
from visiofirm.inference.hub import sam2_checkpoint
from visiofirm.inference.loaded import Shared, placed
from visiofirm.inference.tracking.flow import FlowTracker
from visiofirm.inference.tracking.interpolation import interpolate
from visiofirm.inference.tracking.kinds import Keyframes, Tracker, Tracks
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.inference.tracking.opencv import OpenCvTracker
from visiofirm.services import runs
from visiofirm.services.jobs import JobHandle
from visiofirm.services.media.frame_times import Clip, frame_times
from visiofirm.services.track_links import check_links, dropping_emptied
from visiofirm.services.tracking.frames import frames_of
from visiofirm.services.tracking.linking import ensure_keyframe_tracks
from visiofirm.services.video_tracks import prepare_frames
from visiofirm.storage import local_path

if TYPE_CHECKING:  # torch
    from visiofirm.inference.tracking.sam2 import Sam2Video
    from visiofirm.inference.yolo import Yolo

logger = logging.getLogger(__name__)

_SAM2: Shared[Sam2Video] = Shared()
_POSE: Shared[Yolo] = Shared()


@dataclass(frozen=True, slots=True)
class TrackOutcome:
    """What a run produced: frames that got boxes, and predictions written."""

    frames: int
    stored: int


def run_tracking(
    repo: ProjectRepository,
    video: VideoRecord,
    keyframes: Keyframes,
    end_frame: int,
    settings: TrackSettings,
    handle: JobHandle | None = None,
) -> TrackOutcome:
    """Track from the keyframes up to ``end_frame`` and store the result."""
    last = min(end_frame, video.frame_count - 1)
    keyframes = _checked(keyframes, last, settings, (video.width, video.height))
    user_id = actor.current().user_id
    linked = ensure_keyframe_tracks(repo, video, keyframes, created_by=user_id)
    seeds = prepare_frames(repo, video.video_id, linked, there=lambda _: {})  # no seed is of another class
    if settings.method == "interpolate":
        tracks = interpolate(seeds)
        last = max(seeds)
    else:
        tracks = _followed(repo, video, seeds, last, settings, handle)
    span = (min(seeds), last)
    labels = {one.label for group in seeds.values() for one in group}
    run = runs.create_run(
        repo,
        kind="track",
        model=settings.model,
        parameters={
            **asdict(settings),
            "video_id": video.video_id,
            "start_frame": span[0],
            "end_frame": span[1],
            "labels": [*sorted(labels)],
        },
        origin=settings.origin,
        task_id=repo.tasks.current().task_id,
        user_id=user_id,
    )
    stored = store(repo, video.video_id, tracks, settings.origin, span, labels, run_id=run.id)
    logger.info(
        "Tracked %d frames of %s with %s; stored %d", len(tracks), video.name, settings.origin, stored
    )
    events.emit(
        "tracking.completed",
        project_id=repo.project_id,
        target=str(video.video_id),
        run_id=run.id,
        video=video.name,
        model=Path(settings.model).name,
        frames=len(tracks),
        predictions=stored,
    )
    return TrackOutcome(frames=len(tracks), stored=stored)


def _checked(keyframes: Keyframes, last: int, settings: TrackSettings, size: tuple[int, int]) -> Keyframes:
    """The keyframes up to ``last``; ones the method can't start from are refused."""
    if not keyframes:
        raise ValidationFailed("Tracking needs at least one keyframe")
    within = {n: group for n, group in keyframes.items() if 0 <= n <= last}
    if not within:
        raise ValidationFailed("No keyframe lies in the range", end_frame=last)
    if settings.method == "interpolate" and len(within) < 2:
        raise ValidationFailed("Interpolation needs at least two keyframes", keyframes=len(within))
    if settings.method != "interpolate" and settings.kind == "shape":
        _refuse_outside(within, size)
    if settings.kind == "keypoints":
        for n, group in within.items():
            for one in group:
                if one.kind is not AnnotationKind.KEYPOINTS:
                    raise ValidationFailed("Keypoints track keypoints only", frame=n, label=one.label)
    return within


def _refuse_outside(keyframes: Keyframes, size: tuple[int, int]) -> None:
    for n, group in keyframes.items():
        for one in group:
            if one.box is not None and cut(one.box, size) is None:
                raise ValidationFailed(
                    f"The box of {one.label!r} on frame {n} lies outside the picture",
                    frame=n,
                    label=one.label,
                )


def _cut(keyframes: Keyframes, size: tuple[int, int]) -> Keyframes:
    """The boxes as far as the picture goes: MIL takes gigabytes for one that goes beyond, others fail."""
    return {
        n: [one if one.box is None else replace(one, box=cut(one.box, size)) for one in group]
        for n, group in keyframes.items()
    }


def _followed(
    repo: ProjectRepository,
    video: VideoRecord,
    seeds: Keyframes,
    last: int,
    settings: TrackSettings,
    handle: JobHandle | None,
) -> Tracks:
    if handle is not None and settings.method in ("sam2", "pose"):
        handle.progress(0, f"loading {Path(settings.model).name}")
    with suppress(FileNotFoundError):  # one that is gone is refused when it is opened, by name
        local_path(video.path)
    clip = Clip(video.path, frame_times(repo, video))
    with _tracker(settings) as tracker, closing(frames_of(clip, min(seeds), last, handle)) as frames:
        size = (video.width, video.height)
        return tracker.follow(frames, _cut(seeds, size) if settings.kind == "shape" else seeds, size)


@contextmanager
def _tracker(settings: TrackSettings) -> Iterator[Tracker]:
    """The tracker of a method that looks at the frames, its model loaded for as long as the block runs."""
    if settings.method == "sam2":
        checkpoint, device = sam2_checkpoint(settings.sam_model), placed(settings.device)
        with _SAM2.borrow((checkpoint, device), lambda: _load_sam2(checkpoint, device)) as video:
            from visiofirm.inference.tracking.sam2 import Sam2Tracker

            yield Sam2Tracker(video, settings.output_type)
    elif settings.method == "pose":
        weights, device = settings.pose_model, placed(settings.device)
        with _POSE.borrow((weights, device), lambda: _load_pose(weights, device)) as model:
            from visiofirm.inference.tracking.pose import PoseTracker

            yield PoseTracker(model)
    elif settings.method == "flow":
        yield FlowTracker()
    else:
        yield OpenCvTracker(settings.tracker, use_keyframes=settings.use_keyframes)


def _load_sam2(checkpoint: str, device: str) -> Sam2Video:
    with loading("SAM 2.1"):
        from visiofirm.inference.tracking.sam2 import Sam2Video

        return Sam2Video(checkpoint, device=device)


def _load_pose(weights: str, device: str) -> Yolo:
    with loading(Path(weights).name):
        from visiofirm.inference.yolo import Yolo

        return Yolo(weights, device=device)


def store(
    repo: ProjectRepository,
    video_id: int,
    tracks: Tracks,
    origin: str,
    span: tuple[int, int],
    labels: set[str],
    *,
    run_id: str | None = None,
) -> int:
    """Replace the tracked labels' predictions over ``span``, leaving human annotations alone.

    The whole span, not just the frames tracked this time: a proposal an
    earlier run left where this one lost the object would mix two runs.
    All its frames are held at once, those too that nothing is on yet: the two writes each take some of them,
    and what another run proposed meanwhile goes as well.
    """
    images = repo.videos.images_for(video_id, {*tracks, *range(span[0], span[1] + 1)})
    span_only = AnnotationScope(video_id=video_id, frame_range=span, labels=sorted(labels))
    with repo.project_scope.holding(images.values()):
        human = {f.frame_number for f in repo.videos.annotated_frames(video_id)}
        found = {images[n]: group for n, group in tracks.items() if n not in human}
        with dropping_emptied(repo, images.values(), chain.from_iterable(found.values())):
            repo.predictions.discard(span_only)
            check_links(repo, found)
            return repo.predictions.put(found, origin=origin, run_id=run_id)
