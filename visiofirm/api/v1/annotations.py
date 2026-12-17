"""Annotations, model predictions and object tracking."""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, Header, Query, Response, UploadFile, status

from visiofirm import events
from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject, TaskProject, authorise_project
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import InferenceFailed, NotFound, ValidationFailed
from visiofirm.schemas import (
    Accepted,
    AcceptPredictionsRequest,
    AnnotationOut,
    AnnotationPage,
    AnnotationPatch,
    AnnotationSave,
    AnnotationScope,
    BulkChange,
    Deleted,
    FrameAnnotations,
    JobStatus,
    PreannotateRequest,
    PredictionsPut,
    RelabelRequest,
    SaveResult,
    TrackRequest,
)
from visiofirm.services import annotating, semantic, versioning
from visiofirm.services.jobs import JobHandle
from visiofirm.services.versioning_policy import require_branch_write
from visiofirm.tracker import OPENCV_TRACKERS, TrackSettings, run_tracking

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["annotations"])


def image_id_of(repo: ProjectRepository, name: str, filename: str) -> int:
    path = repo.image_path(filename)
    image = repo.image_by_path(path)
    if image is None:
        raise NotFound("Image not found in project", project=name, image=filename)
    return image.image_id


@router.get(
    "/images/{filename}/annotations",
    response_model=AnnotationPage,
    summary="Annotations and predictions for one image",
)
async def get_annotations(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: TaskProject,
    response: Response,
    ref: str | None = Query(
        default=None, description="A branch, tag or commit; omit for main's working tree."
    ),
) -> AnnotationPage:
    """The ``ETag`` header fingerprints the image's rows; send it back as
    ``If-Match`` on a write to refuse that write if someone changed them since."""
    image_id = image_id_of(repo, name, filename)
    if ref and ref != versioning.MAIN:
        items = versioning.annotations_at(repo, image_id, ref)
        return AnnotationPage(
            annotations=[AnnotationOut.from_domain(a) for a in items],
            predictions=[],
            reviewed=False,
            etag=None,
            ref=ref,
        )
    tag = annotating.etag(repo, image_id)
    response.headers["ETag"] = tag
    return AnnotationPage(
        annotations=[AnnotationOut.from_domain(a) for a in repo.annotations(image_id, predictions=False)],
        predictions=[AnnotationOut.from_domain(a) for a in repo.annotations(image_id, predictions=True)],
        reviewed=repo.is_reviewed(image_id),
        etag=tag,
        ref=versioning.MAIN,
    )


@router.put(
    "/images/{filename}/annotations", response_model=SaveResult, summary="Replace an image's annotations"
)
def save_annotations(
    name: str,
    filename: str,
    body: AnnotationSave,
    user: CurrentUser,
    repo: TaskProject,
    response: Response,
    if_match: str | None = Header(default=None),
    ref: str | None = Query(default=None, description="Write to this branch instead of main."),
) -> SaveResult:
    # ``def``: settling a semantic image's masks is numpy work, kept off the event loop.
    image_id = image_id_of(repo, name, filename)
    annotations = annotating.parse(repo, body.annotations)
    if ref and ref != versioning.MAIN:
        require_branch_write(repo, ref)
        versioning.write_branch(repo, ref, image_id, annotations)
        return SaveResult(saved=len(annotations))
    saved, tag = annotating.save_annotations(
        repo,
        image_id,
        annotations,
        mark_reviewed=body.mark_reviewed and not body.draft,
        keep_predictions=body.draft,
        if_match=if_match,
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


def _semantic_image(repo: ProjectRepository, name: str, filename: str) -> int:
    if repo.task.type.kind is not AnnotationKind.MASK:
        raise ValidationFailed("Only Semantic Segmentation projects have label maps", project=name)
    return image_id_of(repo, name, filename)


@router.get(
    "/images/{filename}/mask",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
    summary="An image's label map, as an indexed PNG",
)
def get_mask(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    predictions: bool = Query(default=False, description="The predictions' label map instead."),
) -> Response:
    """Index ``i + 1`` is the project's ``classes[i]``; 0 is unlabelled. The
    palette is Pascal VOC's, so the PNG opens in colour anywhere."""
    image = repo.require_image_by_id(_semantic_image(repo, name, filename))
    found = repo.annotations(image.image_id, predictions=predictions)
    data = semantic.to_png(found, repo.classes(), image.height, image.width)
    return Response(content=data, media_type="image/png")


@router.put("/images/{filename}/mask", response_model=SaveResult, summary="Replace an image's label map")
def put_mask(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: Projects,
    response: Response,
    file: UploadFile = File(..., description="An indexed or greyscale PNG: index i + 1 is classes[i]."),
    draft: bool = Query(default=False, description="Keep the image's predictions and leave it unreviewed."),
    if_match: str | None = Header(default=None),
) -> SaveResult:
    """The label map becomes the image's annotations, one mask per class. 0
    and 255 (Pascal VOC's void) are unlabelled."""
    image = repo.require_image_by_id(_semantic_image(repo, name, filename))
    masks = semantic.from_png(file.file.read(), repo.classes(), image.height, image.width)
    if draft:
        masks += repo.annotations(image.image_id, predictions=True)
    saved, tag = annotating.save_annotations(
        repo, image.image_id, masks, mark_reviewed=not draft, keep_predictions=draft, if_match=if_match
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


@router.put(
    "/images/{filename}/predictions",
    response_model=SaveResult,
    summary="Write predictions for one image, for a person to review",
)
async def put_predictions(
    name: str,
    filename: str,
    body: PredictionsPut,
    user: CurrentUser,
    repo: TaskProject,
    response: Response,
    if_match: str | None = Header(default=None),
) -> SaveResult:
    """Human annotations are never touched. Items without a confidence are
    stored at 1.0. By default the image's earlier predictions are replaced."""
    image_id = image_id_of(repo, name, filename)
    annotations = annotating.parse(repo, body.predictions)
    saved, tag = annotating.put_predictions(
        repo,
        image_id,
        annotations,
        replace_existing=body.replace,
        if_match=if_match,
        origin=body.origin,
        run_id=body.run_id,
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


@router.patch("/annotations/{annotation_id}", response_model=AnnotationOut, summary="Edit one annotation")
async def patch_annotation(
    name: str,
    annotation_id: int,
    body: AnnotationPatch,
    user: CurrentUser,
    repo: Projects,
    response: Response,
    if_match: str | None = Header(default=None),
) -> AnnotationOut:
    """Relabel or move one annotation or prediction; its id is kept."""
    updated = annotating.patch_annotation(
        repo, annotation_id, body.model_dump(exclude_unset=True), if_match=if_match
    )
    response.headers["ETag"] = annotating.etag(repo, updated.image_id)
    return AnnotationOut.from_domain(updated)


@router.delete("/annotations/{annotation_id}", response_model=AnnotationOut, summary="Delete one annotation")
async def delete_one_annotation(
    name: str,
    annotation_id: int,
    user: CurrentUser,
    repo: Projects,
    if_match: str | None = Header(default=None),
) -> AnnotationOut:
    return AnnotationOut.from_domain(annotating.delete_annotation(repo, annotation_id, if_match=if_match))


def _bulk_scope(repo: ProjectRepository, name: str, body: AnnotationScope) -> dict:
    return {
        "image_ids": _image_ids(repo, name, body.images),
        "annotation_ids": body.annotation_ids,
        "labels": body.classes,
        "origin": body.origin,
        "run_id": body.run_id,
        "kind": body.kind,
    }


@router.post("/annotations/delete", response_model=BulkChange, summary="Delete a set of annotations")
async def delete_annotation_set(
    name: str, body: AnnotationScope, user: CurrentUser, repo: TaskProject
) -> BulkChange:
    """Every annotation and/or prediction the filters match: several boxes on
    one image, one class across some images, everything from one origin…
    ``dry_run`` reports what would go, per class, and changes nothing."""
    result = annotating.delete_many(repo, dry_run=body.dry_run, **_bulk_scope(repo, name, body))
    if body.dry_run:
        return BulkChange(
            dry_run=True,
            would_change=result["would_delete"],
            by_class=result["by_class"],
            images=result["images"],
        )
    return BulkChange(changed=result["deleted"], by_class=result["by_class"], images=result["images"])


@router.post("/annotations/relabel", response_model=BulkChange, summary="Relabel a set of annotations")
async def relabel_annotation_set(
    name: str, body: RelabelRequest, user: CurrentUser, repo: TaskProject
) -> BulkChange:
    """Give every matching annotation and/or prediction the class ``to``,
    which must already exist in the project."""
    result = annotating.relabel_many(repo, body.to, dry_run=body.dry_run, **_bulk_scope(repo, name, body))
    if body.dry_run:
        return BulkChange(
            dry_run=True,
            would_change=result["would_relabel"],
            by_class=result["by_class"],
            images=result["images"],
        )
    return BulkChange(changed=result["relabelled"], by_class=result["by_class"], images=result["images"])


@router.get(
    "/videos/{video_id}/annotations",
    response_model=dict[int, FrameAnnotations],
    summary="Every annotation of a video, by frame",
)
def video_annotations(
    name: str, video_id: int, user: CurrentUser, repo: TaskProject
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
    repo: TaskProject,
) -> SaveResult:
    saved = annotating.save_frame(
        repo,
        video_id,
        frame_number,
        annotating.parse(repo, body.annotations),
        user_id=user.id,
        mark_reviewed=body.mark_reviewed,
        draft=body.draft,
    )
    return SaveResult(saved=saved)


@router.delete("/annotations", response_model=Deleted, summary="Delete annotations")
async def delete_annotations(
    name: str,
    user: CurrentUser,
    repo: TaskProject,
    image: str | None = Query(default=None, description="Filename; omit for the whole project."),
    video_id: int | None = Query(default=None),
    start_frame: int | None = Query(default=None, ge=0),
    end_frame: int | None = Query(default=None, ge=0),
    predictions: bool | None = Query(default=None, description="true deletes only predictions."),
    mine_only: bool = Query(default=False),
    dry_run: bool = Query(default=False, description="Count what would be deleted; change nothing."),
) -> Deleted:
    frame_range = (start_frame, end_frame) if start_frame is not None and end_frame is not None else None
    image_id = image_id_of(repo, name, image) if image else None
    user_id = user.id if mine_only else None
    if dry_run:
        would = repo.count_deletable(
            image_id=image_id,
            video_id=video_id,
            frame_range=frame_range,
            user_id=user_id,
            predictions=predictions,
        )
        return Deleted(deleted=0, dry_run=True, would_delete=would)

    events.emit(
        "annotations.deleted", project_id=repo.project_id, target=image or "*", predictions=predictions
    )
    return Deleted(
        deleted=annotating.delete_scope(
            repo,
            image_id=image_id,
            video_id=video_id,
            frame_range=frame_range,
            user_id=user_id,
            predictions=predictions,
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
    from visiofirm.services.preannotate import start_preannotation as start

    return JobStatus(**start(jobs, repo, body, user.id).snapshot())


def _image_ids(repo: ProjectRepository, name: str, filenames: list[str] | None) -> list[int] | None:
    return None if filenames is None else [image_id_of(repo, name, f) for f in filenames]


@router.post("/predictions/accept", response_model=Accepted, summary="Promote predictions to annotations")
async def accept_predictions(
    name: str, body: AcceptPredictionsRequest, user: CurrentUser, repo: TaskProject
) -> Accepted:
    """Everything above ``min_confidence``, optionally limited to some images,
    some prediction ids or one origin. ``dry_run`` reports and changes nothing."""
    authorise_project(repo.folder, user.id, write=True, action="review")
    result = annotating.accept(
        repo,
        dry_run=body.dry_run,
        min_confidence=body.min_confidence,
        video_id=body.video_id,
        image_ids=_image_ids(repo, name, body.images),
        annotation_ids=body.annotation_ids,
        origin=body.origin,
        labels=body.classes,
        run_id=body.run_id,
    )
    if body.dry_run:
        return Accepted(accepted=0, dry_run=True, would_accept=result["would_accept"])
    return Accepted(accepted=result["accepted"])


@router.delete("/predictions", response_model=Deleted, summary="Discard predictions")
async def delete_predictions(
    name: str,
    user: CurrentUser,
    repo: TaskProject,
    image: list[str] | None = Query(default=None, description="Only predictions on these files."),
    annotation_id: list[int] | None = Query(default=None, description="Only these predictions."),
    origin: str | None = Query(default=None, description="Only this origin; '*' is a wildcard."),
    class_: list[str] | None = Query(default=None, alias="class", description="Only these classes."),
    run_id: str | None = Query(default=None, description="Only predictions from this run."),
    max_confidence: float | None = Query(default=None, ge=0, le=1),
    dry_run: bool = Query(default=False),
) -> Deleted:
    scope = {
        "image_ids": _image_ids(repo, name, image),
        "annotation_ids": annotation_id,
        "origin": origin,
        "labels": class_,
        "run_id": run_id,
    }
    if max_confidence is not None:
        keep = {
            a.annotation_id
            for a in repo.predictions_matching(**scope)
            if (a.confidence or 0) <= max_confidence
        }
        scope["annotation_ids"] = sorted(keep & set(annotation_id)) if annotation_id else sorted(keep)
    result = annotating.discard(repo, dry_run=dry_run, **scope)
    if dry_run:
        return Deleted(deleted=0, dry_run=True, would_delete=result["would_delete"])
    return Deleted(deleted=result["deleted"])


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

    if body.kind == "keypoints":
        if body.method not in ("interpolate", "flow", "pose"):
            raise ValidationFailed("Keypoints track with interpolate, flow or pose", method=body.method)
    elif body.method in ("flow", "pose"):
        raise ValidationFailed("flow and pose track keypoints, not shapes", method=body.method)
    if body.kind != "keypoints" and body.method == "cv2" and body.tracker_type not in OPENCV_TRACKERS:
        raise ValidationFailed(
            "This OpenCV tracker is not in the installed cv2 build",
            tracker_type=body.tracker_type,
            options=list(OPENCV_TRACKERS),
        )
    if body.method == "pose":
        from visiofirm.inference.registry import ULTRALYTICS_HINT, ultralytics_installed

        if not ultralytics_installed():
            raise InferenceFailed("Pose tracking needs the Ultralytics extra", hint=ULTRALYTICS_HINT)
    video = repo.require_video(video_id)
    # Seeds are boxes, a polygon by its bounds, or skeleton joints; each keyed by its frame.
    keyframes: dict[int, list[Annotation]] = {}
    for item, seed in zip(body.annotations, annotating.parse(repo, body.annotations), strict=True):
        frame_number = body.start_frame if item.keyframe_frame is None else item.keyframe_frame
        if not body.start_frame <= frame_number <= body.end_frame:
            continue
        if body.kind == "keypoints":
            if seed.kind is not AnnotationKind.KEYPOINTS:
                raise ValidationFailed(
                    "Keypoint tracking needs keypoint seeds", frame=frame_number, label=item.label
                )
            keyframes.setdefault(frame_number, []).append(seed)
            continue
        box = seed.bounds
        if box is None:
            continue
        if body.bbox_padding_px:
            box = box.padded(body.bbox_padding_px, bounds=(video.width, video.height))
        keyframes.setdefault(frame_number, []).append(
            Annotation(
                label=item.label,
                kind=AnnotationKind.RECT,
                box=box,
                track_id=seed.track_id,
                attributes=seed.attributes,
            )
        )
    if not keyframes:
        raise ValidationFailed("No annotation in the range carried a usable seed")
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

    from visiofirm import actor

    who = actor.for_user(user.id)

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            outcome = run_tracking(repo, video, keyframes, body.end_frame, settings, handle)
        return {"frames": outcome.frames, "stored": outcome.stored}

    job = jobs.submit("track", f"track:{name}:{video_id}", work, project=repo.folder)
    return JobStatus(**job.snapshot())
