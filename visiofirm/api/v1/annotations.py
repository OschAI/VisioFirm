"""An image's annotations and label map, and changes to many annotations at once."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile

from visiofirm import events
from visiofirm.api.deps import CurrentUser, Projects, ReadableProject, TaskOrBranch, TaskProject
from visiofirm.api.errors import refusals
from visiofirm.api.filters import check_filters
from visiofirm.db.annotation_scope import AnnotationScope, Kind
from visiofirm.db.engine import at_one_moment, atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind
from visiofirm.errors import IncompleteScope, NotFound, PreconditionFailed, ValidationFailed
from visiofirm.schemas.annotations import (
    AnnotationOut,
    AnnotationPage,
    AnnotationPatch,
    BulkChange,
    ImageAnnotationSave,
    RelabelRequest,
    SaveResult,
)
from visiofirm.schemas.annotations import AnnotationScope as BulkScope
from visiofirm.schemas.base import Deleted
from visiofirm.services import semantic
from visiofirm.services.annotating import many, parsing, saving, single
from visiofirm.services.annotating.batch import ids_by_name
from visiofirm.services.etags import etag
from visiofirm.services.versions import branches, reading, refs
from visiofirm.services.versions.policy import require_branch_write

router = APIRouter(prefix="/projects/{name}", tags=["annotations"], dependencies=[Depends(check_filters)])


def image_id_of(repo: ProjectRepository, name: str, filename: str) -> int:
    image = repo.images.find(repo.images.path(filename))
    if image is None:
        raise NotFound("Image not found in project", project=name, image=filename)
    return image.image_id


def image_ids_of(repo: ProjectRepository, name: str, filenames: list[str] | None) -> list[int] | None:
    """The ids of these files, or None for every image."""
    if filenames is None:
        return None
    known = ids_by_name(repo, name, filenames)
    return [known[filename] for filename in filenames]


@router.get(
    "/images/{filename}/annotations",
    response_model=AnnotationPage,
    summary="Annotations and suggestions for one image",
)
def get_annotations(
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
    if ref and ref != refs.MAIN:
        items = reading.annotations_at(repo, image_id, ref)
        return AnnotationPage(
            annotations=[AnnotationOut.from_domain(a) for a in items],
            predictions=[],
            reviewed=False,
            etag=None,
            ref=ref,
        )
    with at_one_moment():
        response.headers["ETag"] = tag = etag(repo, image_id)
        found = repo.annotations.of_image(image_id)
        reviewed = repo.images.is_reviewed(image_id)
    return AnnotationPage(
        annotations=[AnnotationOut.from_domain(a) for a in found if not a.is_prediction],
        predictions=[AnnotationOut.from_domain(a) for a in found if a.is_prediction],
        reviewed=reviewed,
        etag=tag,
        ref=refs.MAIN,
    )


@router.put(
    "/images/{filename}/annotations",
    response_model=SaveResult,
    summary="Replace an image's annotations",
    responses=refusals(PreconditionFailed),
)
def save_annotations(
    name: str,
    filename: str,
    body: ImageAnnotationSave,
    user: CurrentUser,
    repo: TaskOrBranch,
    response: Response,
    if_match: str | None = Header(default=None),
    ref: str | None = Query(default=None, description="Write to this branch instead of main."),
) -> SaveResult:
    # ``def``: settling a semantic image's masks is numpy work, kept off the event loop.
    image_id = image_id_of(repo, name, filename)
    annotations = parsing.parse(repo, body.annotations)
    if ref and ref != refs.MAIN:
        require_branch_write(repo, ref)
        branches.write_branch(repo, ref, image_id, annotations)
        return SaveResult(saved=len(annotations))
    saved, tag = saving.save_annotations(
        repo,
        image_id,
        annotations,
        mark_reviewed=body.mark_reviewed and not body.draft,
        keep_predictions=body.draft,
        if_match=if_match,
        seen=body.stage,
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


def _semantic_image(repo: ProjectRepository, name: str, filename: str) -> int:
    if repo.tasks.current().type.kind is not AnnotationKind.MASK:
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
    image = repo.images.get(_semantic_image(repo, name, filename))
    found = repo.annotations.of_image(image.image_id, predictions=predictions)
    data = semantic.to_png(found, repo.classes.names(), image.height, image.width)
    return Response(content=data, media_type="image/png")


@router.put(
    "/images/{filename}/mask",
    response_model=SaveResult,
    summary="Replace an image's label map",
    responses=refusals(PreconditionFailed),
)
def put_mask(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: Projects,
    response: Response,
    file: UploadFile = File(..., description="An indexed or greyscale PNG: index i + 1 is classes[i]."),
    draft: bool = Query(default=False, description="Keep the image's suggestions and leave it unreviewed."),
    if_match: str | None = Header(default=None),
) -> SaveResult:
    """The label map becomes the image's annotations, one mask per class. 0
    and 255 (Pascal VOC's void) are unlabelled."""
    image = repo.images.get(_semantic_image(repo, name, filename))
    masks = semantic.from_png(file.file.read(), repo.classes.names(), image.height, image.width)
    if draft:
        masks += repo.annotations.of_image(image.image_id, predictions=True)
    saved, tag = saving.save_annotations(
        repo, image.image_id, masks, mark_reviewed=not draft, keep_predictions=draft, if_match=if_match
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


@router.patch(
    "/annotations/{annotation_id}",
    response_model=AnnotationOut,
    summary="Edit one annotation",
    responses=refusals(PreconditionFailed),
)
def patch_annotation(
    name: str,
    annotation_id: int,
    body: AnnotationPatch,
    user: CurrentUser,
    repo: Projects,
    response: Response,
    if_match: str | None = Header(default=None),
) -> AnnotationOut:
    """Move one annotation or suggestion, or change its class; its id is kept."""
    with atomic():  # the tag of what this stored, not of what somebody else stored right after
        updated = single.patch_annotation(
            repo, annotation_id, body.model_dump(exclude_unset=True), if_match=if_match
        )
        if updated.image_id is not None:  # every stored one has its image
            response.headers["ETag"] = etag(repo, updated.image_id)
    return AnnotationOut.from_domain(updated)


@router.delete(
    "/annotations/{annotation_id}",
    response_model=AnnotationOut,
    summary="Delete one annotation",
    responses=refusals(PreconditionFailed),
)
def delete_one_annotation(
    name: str,
    annotation_id: int,
    user: CurrentUser,
    repo: Projects,
    if_match: str | None = Header(default=None),
) -> AnnotationOut:
    return AnnotationOut.from_domain(single.delete_annotation(repo, annotation_id, if_match=if_match))


def _bulk_scope(repo: ProjectRepository, name: str, body: BulkScope) -> AnnotationScope:
    return AnnotationScope(
        image_ids=image_ids_of(repo, name, body.images),
        annotation_ids=body.annotation_ids,
        labels=body.classes,
        origin=body.origin,
        run_id=body.run_id,
    )


@router.post("/annotations/delete", response_model=BulkChange, summary="Delete a set of annotations")
def delete_annotation_set(name: str, body: BulkScope, user: CurrentUser, repo: TaskProject) -> BulkChange:
    """Every annotation and/or suggestion the filters match: several boxes on
    one image, one class across some images, everything from one origin…
    ``dry_run`` reports what would go, per class, and changes nothing.

    On more than one image this needs the review permission. The frames of one
    video count as one image."""
    wanted = _bulk_scope(repo, name, body)
    result = many.delete_many(repo, wanted, kind=body.kind, dry_run=body.dry_run)
    if body.dry_run:
        return BulkChange(
            dry_run=True,
            would_change=result["would_delete"],
            by_class=result["by_class"],
            images=result["images"],
        )
    return BulkChange(changed=result["deleted"], by_class=result["by_class"], images=result["images"])


@router.post("/annotations/relabel", response_model=BulkChange, summary="Relabel a set of annotations")
def relabel_annotation_set(
    name: str, body: RelabelRequest, user: CurrentUser, repo: TaskProject
) -> BulkChange:
    """Give every matching annotation and/or suggestion the class ``to``,
    which must already exist in the project."""
    result = many.relabel_many(
        repo, body.to, _bulk_scope(repo, name, body), kind=body.kind, dry_run=body.dry_run
    )
    if body.dry_run:
        return BulkChange(
            dry_run=True,
            would_change=result["would_relabel"],
            by_class=result["by_class"],
            images=result["images"],
        )
    return BulkChange(changed=result["relabelled"], by_class=result["by_class"], images=result["images"])


@router.delete("/annotations", response_model=Deleted, summary="Delete annotations")
def delete_annotations(
    name: str,
    user: CurrentUser,
    repo: TaskProject,
    image: str | None = Query(default=None, description="Filename; omit for the whole project."),
    video_id: int | None = Query(default=None),
    start_frame: int | None = Query(default=None, ge=0),
    end_frame: int | None = Query(default=None, ge=0),
    predictions: bool | None = Query(default=None, description="true deletes only suggestions."),
    mine_only: bool = Query(default=False),
    dry_run: bool = Query(default=False, description="Count what would be deleted; change nothing."),
) -> Deleted:
    """On more than one image this needs the review permission. The frames of one video count as one image."""
    if (start_frame is None) != (end_frame is None):
        raise IncompleteScope("Give both start_frame and end_frame")
    image_ids = None if image is None else [image_id_of(repo, name, image)]
    if image_ids is not None and video_id is not None:
        raise IncompleteScope("Name an image or a video, not both", video_id=video_id)
    wanted = AnnotationScope(
        image_ids=image_ids,
        video_id=video_id,
        frame_range=None if start_frame is None or end_frame is None else (start_frame, end_frame),
        user_id=user.id if mine_only else None,
    )
    kind: Kind = "all" if predictions is None else "predictions" if predictions else "annotations"
    deleted = many.clear(repo, wanted, kind=kind, dry_run=dry_run)
    if dry_run:
        return Deleted(deleted=0, dry_run=True, would_delete=deleted)
    events.emit(
        "annotations.deleted", project_id=repo.project_id, target=image or "*", predictions=predictions
    )
    return Deleted(deleted=deleted)
