"""Objects followed across a video's frames."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from visiofirm.api.deps import CurrentUser, Jobs, Projects
from visiofirm.api.filters import check_filters
from visiofirm.core import actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind, VideoRecord
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.inference.tracking.opencv import opencv_tracker
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.tracks import TrackRequest
from visiofirm.services.annotating import parsing
from visiofirm.services.jobs import JobHandle
from visiofirm.services.track_links import check_class
from visiofirm.services.tracking.running import run_tracking

router = APIRouter(prefix="/projects/{name}", tags=["annotations"], dependencies=[Depends(check_filters)])


def _check_request(body: TrackRequest) -> None:
    """That the range runs forwards and the method follows this kind of object, with what is installed."""
    if body.end_frame < body.start_frame:
        raise ValidationFailed(
            "end_frame must not precede start_frame",
            start_frame=body.start_frame,
            end_frame=body.end_frame,
        )
    if body.kind == "keypoints":
        if body.method not in ("interpolate", "flow", "pose"):
            raise ValidationFailed("Keypoints track with interpolate, flow or pose", method=body.method)
    elif body.method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints, not shapes", method=body.method)
    elif body.method == "cv2":
        opencv_tracker(body.tracker_type)
    if body.method == "pose":
        from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

        if not ultralytics_installed():
            raise InferenceFailed("Pose tracking needs the Ultralytics extra", hint=ULTRALYTICS_HINT)


def _keyframes(
    repo: ProjectRepository, video: VideoRecord, body: TrackRequest
) -> dict[int, list[Annotation]]:
    """What to follow, by frame: boxes, a polygon by its bounds, or skeleton joints."""
    keyframes: dict[int, list[Annotation]] = {}
    for item, seed in zip(body.annotations, parsing.parse(repo, body.annotations), strict=True):
        frame_number = body.start_frame if item.keyframe_frame is None else item.keyframe_frame
        if not body.start_frame <= frame_number <= body.end_frame:
            continue
        check_class(repo, seed)
        if body.kind == "keypoints":
            if seed.kind is not AnnotationKind.KEYPOINTS:
                raise ValidationFailed(
                    "Keypoint tracking needs keypoint seeds", frame=frame_number, label=item.label
                )
            keyframes.setdefault(frame_number, []).append(seed)
        elif (box := seed.bounds) is not None:
            if body.bbox_padding_px:
                box = box.padded(body.bbox_padding_px, bounds=(video.width, video.height))
            shape = Annotation(
                label=item.label,
                kind=AnnotationKind.RECT,
                box=box,
                track_id=seed.track_id,
                attributes=seed.attributes,
            )
            keyframes.setdefault(frame_number, []).append(shape)
    if not keyframes:
        raise ValidationFailed("No annotation in the range carried a usable seed")
    return keyframes


@router.post(
    "/videos/{video_id}/tracking",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Track objects across frames",
)
def track_objects(
    name: str,
    video_id: int,
    body: TrackRequest,
    user: CurrentUser,
    repo: Projects,
    jobs: Jobs,
) -> JobStatus:
    """Propagate the given annotations from ``start_frame`` to ``end_frame``."""
    _check_request(body)
    video = repo.videos.get(video_id)
    keyframes = _keyframes(repo, video, body)
    settings = TrackSettings(
        method=body.method,
        kind=body.kind,
        tracker_type=body.tracker_type,
        use_keyframes=body.use_keyframes,
        output_type=body.output_type,
        sam_model=body.sam_model,
        pose_model=body.pose_model,
        device=body.device,
    )

    who = actor.for_user(user.id)

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            outcome = run_tracking(repo, video, keyframes, body.end_frame, settings, handle)
        return {"frames": outcome.frames, "stored": outcome.stored}

    return jobs.submit("track", f"track:{name}:{video_id}", work, project=repo.folder).status()
