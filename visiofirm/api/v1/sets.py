"""Annotation sets: several people annotating the same image, each on their own."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response, status

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.schemas.annotations import AnnotationOut
from visiofirm.schemas.sets import (
    AnnotationSetCreate,
    AnnotationSetOut,
    AnnotationSetPage,
    AnnotationSets,
    AnnotationSetSave,
    Comparison,
    ImageHistory,
)
from visiofirm.services import annotation_sets
from visiofirm.services.annotating import parsing

router = APIRouter(prefix="/projects/{name}", tags=["annotation sets"])


@router.get("/images/{filename}/sets", response_model=AnnotationSets, summary="An image's annotation sets")
def list_sets(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> AnnotationSets:
    """Every person's set, oldest first. In blind mode a set someone else owns
    is ``hidden`` from an annotator until they submit their own."""
    return annotation_sets.list_sets(repo, image_id_of(repo, name, filename), user.id)


@router.post(
    "/images/{filename}/sets",
    response_model=AnnotationSetOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start your own annotation of an image",
)
def create_set(
    name: str, filename: str, body: AnnotationSetCreate, user: CurrentUser, repo: Projects
) -> AnnotationSetOut:
    """One set per person per image: a second one is refused (409)."""
    return annotation_sets.create_set(repo, image_id_of(repo, name, filename), user.id, body.start)


@router.get("/images/{filename}/history", response_model=ImageHistory, summary="An image's saves")
def image_history(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    limit: int = Query(default=50, ge=1, le=500),
) -> ImageHistory:
    """Who saved, submitted, approved or sent back the image, newest first: its final
    annotation and every person's set. Saves made before 2.0.0 were not logged."""
    return annotation_sets.saves(repo, image_id_of(repo, name, filename), user.id, limit=limit)


@router.get("/sets/{set_id}/annotations", response_model=AnnotationSetPage, summary="One annotation set")
def get_set(name: str, set_id: int, user: CurrentUser, repo: ReadableProject) -> AnnotationSetPage:
    listed, items = annotation_sets.read_set(repo, set_id, user.id)
    return AnnotationSetPage(set=listed, annotations=[AnnotationOut.from_domain(a) for a in items])


@router.put("/sets/{set_id}/annotations", response_model=AnnotationSetOut, summary="Save your annotation set")
def save_set(
    name: str, set_id: int, body: AnnotationSetSave, user: CurrentUser, repo: Projects
) -> AnnotationSetOut:
    """Replace the set's objects. ``submit`` marks it done; saving without it reopens it as a draft."""
    annotations = parsing.parse(repo, body.annotations)
    return annotation_sets.save_set(repo, set_id, user.id, annotations, submit=body.submit)


@router.delete("/sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an annotation set")
def delete_set(name: str, set_id: int, user: CurrentUser, repo: Projects) -> Response:
    annotation_sets.delete_set(repo, set_id, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/images/{filename}/compare", response_model=Comparison, summary="Compare an image's annotations")
def compare_sets(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    ai: bool = Query(default=False, description="Count the suggestions as one more participant."),
    run_id: str | None = Query(default=None, description="Count only this model run as the model."),
) -> Comparison:
    """The submitted sets matched object by object (Hungarian assignment on IoU >= 0.5),
    with each pair's F1 and the image's agreement. To keep a merge, save the
    chosen objects as the image's annotations."""
    return annotation_sets.comparison(
        repo, image_id_of(repo, name, filename), user.id, with_ai=ai, run_id=run_id
    )
