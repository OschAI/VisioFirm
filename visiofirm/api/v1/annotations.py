"""Annotations, model predictions and object tracking."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Query, status

from visiofirm.api.deps import CurrentUser, Jobs, Projects
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import (
    Accepted,
    AcceptPredictionsRequest,
    AnnotationOut,
    AnnotationPage,
    AnnotationSave,
    Deleted,
    FrameAnnotations,
    JobStatus,
    PreannotateRequest,
    SaveResult,
    TrackRequest,
)
from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["annotations"])


def _image_id(repo: ProjectRepository, name: str, filename: str) -> int:
    path = str((repo.images_dir / Path(filename).name).resolve())
    image = repo.image_by_path(path)
    if image is None:
        raise NotFound("Image not found in project", project=name, image=filename)
    return image.image_id


@router.get(
    "/images/{filename}/annotations",
    response_model=AnnotationPage,
    summary="Annotations and predictions for one image",
)
async def get_annotations(name: str, filename: str, user: CurrentUser, repo: Projects) -> AnnotationPage:
    image_id = _image_id(repo, name, filename)
    return AnnotationPage(
        annotations=[AnnotationOut.from_domain(a) for a in repo.annotations(image_id, predictions=False)],
        predictions=[AnnotationOut.from_domain(a) for a in repo.annotations(image_id, predictions=True)],
        reviewed=repo.is_reviewed(image_id),
    )


@router.put(
    "/images/{filename}/annotations", response_model=SaveResult, summary="Replace an image's annotations"
)
async def save_annotations(
    name: str, filename: str, body: AnnotationSave, user: CurrentUser, repo: Projects
) -> SaveResult:
    image_id = _image_id(repo, name, filename)
    annotations = [item.to_domain(repo.setup_type) for item in body.annotations]
    return SaveResult(
        saved=repo.replace_annotations(
            image_id,
            annotations,
            user_id=user.id,
            mark_reviewed=body.mark_reviewed and not body.draft,
            keep_predictions=body.draft,
        )
    )


@router.get(
    "/videos/{video_id}/annotations",
    response_model=dict[int, FrameAnnotations],
    summary="Every annotation of a video, by frame",
)
async def video_annotations(
    name: str, video_id: int, user: CurrentUser, repo: Projects
) -> dict[int, FrameAnnotations]:
    repo.require_video(video_id)
    return {
        frame: FrameAnnotations(
            annotations=[AnnotationOut.from_domain(a) for a in group if not a.is_prediction],
            predictions=[AnnotationOut.from_domain(a) for a in group if a.is_prediction],
        )
        for frame, group in repo.video_annotations(video_id).items()
    }


@router.put(
    "/videos/{video_id}/frames/{frame_number}/annotations",
    response_model=SaveResult,
    summary="Replace a video frame's annotations",
)
async def save_frame_annotations(
    name: str,
    video_id: int,
    frame_number: int,
    body: AnnotationSave,
    user: CurrentUser,
    repo: Projects,
) -> SaveResult:
    if frame_number < 0:
        raise ValidationFailed("frame_number must be non-negative", frame_number=frame_number)
    image_id = repo.frame_image_id(video_id, frame_number)
    setup_type = repo.setup_type
    annotations = [item.to_domain(setup_type) for item in body.annotations]
    return {
        "saved": repo.replace_annotations(
            image_id,
            annotations,
            user_id=user.id,
            mark_reviewed=body.mark_reviewed and not body.draft,
            keep_predictions=body.draft,
        )
    }


@router.delete("/annotations", response_model=Deleted, summary="Delete annotations")
async def delete_annotations(
    name: str,
    user: CurrentUser,
    repo: Projects,
    image: str | None = Query(default=None, description="Filename; omit for the whole project."),
    video_id: int | None = Query(default=None),
    start_frame: int | None = Query(default=None, ge=0),
    end_frame: int | None = Query(default=None, ge=0),
    predictions: bool | None = Query(default=None, description="true deletes only predictions."),
    mine_only: bool = Query(default=False),
) -> Deleted:
    frame_range = (start_frame, end_frame) if start_frame is not None and end_frame is not None else None
    return Deleted(
        deleted=repo.delete_annotations(
            image_id=_image_id(repo, name, image) if image else None,
            video_id=video_id,
            frame_range=frame_range,
            user_id=user.id if mine_only else None,
            predictions=predictions,
            unmark_reviewed=predictions is not True,
        )
    )


@router.post(
    "/predictions",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start AI pre-annotation",
)
async def start_preannotation(
    name: str, body: PreannotateRequest, user: CurrentUser, repo: Projects, jobs: Jobs
) -> JobStatus:
    from visiofirm.services.preannotate import run_preannotation

    job = jobs.submit(
        "preannotate",
        f"preannotate:{name}",
        lambda handle: run_preannotation(repo, body, handle),
        # Lets a worker process pick this up; a closure cannot cross a process
        # boundary, so services.tasks rebuilds the run from this payload.
        payload={"project": name, "request": body.model_dump(mode="json")},
    )
    return JobStatus(**job.snapshot())


@router.post("/predictions/accept", response_model=Accepted, summary="Promote predictions to annotations")
async def accept_predictions(
    name: str, body: AcceptPredictionsRequest, user: CurrentUser, repo: Projects
) -> Accepted:
    return Accepted(
        accepted=repo.accept_predictions(
            user_id=user.id, min_confidence=body.min_confidence, video_id=body.video_id
        )
    )


@router.delete("/predictions", response_model=Deleted, summary="Discard predictions")
async def delete_predictions(name: str, user: CurrentUser, repo: Projects) -> Deleted:
    return Deleted(deleted=repo.delete_annotations(predictions=True, unmark_reviewed=False))


@router.post(
    "/videos/{video_id}/tracking",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Track objects across frames",
)
async def track_objects(
    name: str,
    video_id: int,
    body: TrackRequest,
    user: CurrentUser,
    repo: Projects,
    jobs: Jobs,
) -> JobStatus:
    """Propagate the given annotations from ``start_frame`` to ``end_frame``."""
    if body.end_frame < body.start_frame:
        raise ValidationFailed(
            "end_frame must not precede start_frame",
            start_frame=body.start_frame,
            end_frame=body.end_frame,
        )

    video = repo.require_video(video_id)
    setup_type = repo.setup_type
    seeds = []
    for item in body.annotations:
        annotation = item.to_domain(setup_type)
        box = annotation.bounds
        if box is None:
            continue
        if body.bbox_padding_px:
            box = box.padded(body.bbox_padding_px, bounds=(video.width, video.height))
        seed = {"bbox": list(box.xywh), "label": annotation.label}
        if item.keyframe_frame is not None:
            seed["keyframe_frame"] = item.keyframe_frame
        seeds.append(seed)
    if not seeds:
        raise ValidationFailed("No annotation carried a usable box")

    def work(handle: JobHandle) -> dict[str, int]:
        from visiofirm.tracker import VFTracker

        tracker = VFTracker(
            project=repo,
            video_path=video.path,
            start_frame=body.start_frame,
            end_frame=body.end_frame,
            initial_annotations=seeds,
            method=body.method,
            tracker_type=body.tracker_type,
            use_keyframes=body.use_keyframes,
            output_type=body.output_type,
            sam_model=body.sam_model,
            device=body.device,
        )
        tracker.run()
        handle.progress(100, "tracking complete")
        return {"frames": body.end_frame - body.start_frame + 1, "stored": tracker.push_to_db() or 0}

    job = jobs.submit("track", f"track:{name}:{video_id}", work)
    return JobStatus(**job.snapshot())
