"""Operations an agent (or a careful person) needs beyond plain CRUD.

Detection on one image with any prompt, review flags, similarity search and the
labelling guide.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from fastapi import APIRouter, Query, status
from pydantic import JsonValue

from visiofirm.api.deps import (
    CurrentUser,
    Jobs,
    Picture,
    Projects,
    ProjectSetup,
    ReadableProject,
    TaskProject,
    WritingUser,
)
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.annotations import AnnotationOut
from visiofirm.schemas.assists import (
    DetectOut,
    DetectRequest,
    FlagIn,
    FlagOut,
    FlagResolve,
    GuideAck,
    GuideOut,
    LabelingGuide,
    SimilarImage,
    SimilarityQuery,
)
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.predictions import PreannotateRequest
from visiofirm.services import guide
from visiofirm.services.annotating import flagging, proposals

router = APIRouter(prefix="/projects/{name}", tags=["assist"])


# ------------------------------------------------------------------- detection
@router.post("/images/{filename}/detect", response_model=DetectOut, summary="Detect objects in one image now")
def detect_one(
    name: str, filename: str, body: DetectRequest, user: CurrentUser, repo: TaskProject, record: Picture
) -> DetectOut:
    """Run the detector on this image with any prompt and return what it finds.

    Nothing is stored unless ``save_as_predictions``: try a prompt on a few
    images, look at the results, then run the batch with the prompt that worked.
    """
    from visiofirm.services.detect import detect
    from visiofirm.services.preannotate.prompting import prompting

    plan = prompting(repo.classes.names(), only=body.classes, prompt_map=body.prompt_map, prompt=body.prompt)
    found = detect(
        record.path,
        repo.tasks.current().type,
        plan,
        PreannotateRequest(
            mode=body.mode, model=body.model, box_threshold=body.box_threshold, device=body.device
        ),
    )
    saved = 0
    if body.save_as_predictions:
        model_used = (found[0].origin or "").split(":", 1)[-1] if found else ""
        saved, _ = proposals.put_predictions(
            repo,
            record.image_id,
            found,
            origin=found[0].origin if found else None,
            run_kind="detect",
            run_model=model_used or body.model,
            run_parameters={
                "mode": body.mode,
                "model": body.model,
                "box_threshold": body.box_threshold,
                "prompt": body.prompt,
                "classes": None if body.classes is None else [*body.classes],
                "prompt_map": None if body.prompt_map is None else {**body.prompt_map},
            },
        )
    return DetectOut(
        image=Path(record.path).name,
        detections=[AnnotationOut.from_domain(a) for a in found],
        saved=saved,
    )


# ----------------------------------------------------------------------- flags
def _flags_out(repo: ProjectRepository, rows: Sequence[Mapping[str, JsonValue]]) -> list[FlagOut]:
    known = [{key: value for key, value in row.items() if key in FlagOut.model_fields} for row in rows]
    flags = [FlagOut.model_validate(row) for row in known]
    names = repo.images.filenames({flag.image_id for flag in flags})
    # Without a name where the image was deleted after it was flagged.
    return [flag.model_copy(update={"image": names.get(flag.image_id)}) for flag in flags]


@router.post(
    "/images/{filename}/flags",
    response_model=FlagOut,
    status_code=status.HTTP_201_CREATED,
    summary="Flag an image or annotation for human review",
)
def raise_flag(name: str, filename: str, body: FlagIn, user: CurrentUser, repo: Projects) -> FlagOut:
    raised = flagging.flag(repo, image_id_of(repo, name, filename), body.reason, body.annotation_id)
    return _flags_out(repo, [raised])[0]


@router.get("/flags", response_model=list[FlagOut], summary="Review flags")
def list_flags(
    name: str,
    user: CurrentUser,
    repo: Projects,
    open_only: bool = Query(default=True, alias="open"),
    image: str | None = Query(default=None),
) -> list[FlagOut]:
    rows = repo.flags.all(open_only=open_only, image_id=image_id_of(repo, name, image) if image else None)
    return _flags_out(repo, rows)


@router.post("/flags/{flag_id}/resolve", response_model=FlagOut, summary="Resolve a review flag")
def resolve_flag(name: str, flag_id: int, body: FlagResolve, user: CurrentUser, repo: Projects) -> FlagOut:
    return _flags_out(repo, [flagging.resolve_flag(repo, flag_id, body.resolution)])[0]


# ------------------------------------------------------------------ similarity
@router.post(
    "/similarity/index",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Compute CLIP embeddings for the project's images",
)
def build_index(name: str, user: CurrentUser, repo: Projects, jobs: Jobs) -> JobStatus:
    from visiofirm.services.similarity import index_project

    return index_project(jobs, repo).status()


@router.post("/similarity/search", response_model=list[SimilarImage], summary="Find similar images")
def similar(name: str, body: SimilarityQuery, user: CurrentUser, repo: Projects) -> list[SimilarImage]:
    """By example image or by text ("a forklift carrying pallets")."""
    from visiofirm.services.similarity import search

    image_id = image_id_of(repo, name, body.image) if body.image else None
    hits = search([repo.project_id], image_id=image_id, text=body.text, k=body.k)
    return [
        SimilarImage.model_validate(
            {"image": Path(str(hit["path"])).name, "image_id": hit["image_id"], "score": hit["score"]}
        )
        for hit in hits
    ]


# ----------------------------------------------------------------------- guide
@router.get("/guide", response_model=GuideOut, summary="The labelling guide")
def get_guide(name: str, user: CurrentUser, repo: Projects) -> GuideOut:
    """Its text and version, and whether you have acknowledged that version."""
    return guide.read(repo, user.id)


@router.put("/guide", response_model=GuideOut, summary="Replace the labelling guide")
def put_guide(name: str, body: LabelingGuide, user: CurrentUser, repo: ProjectSetup) -> GuideOut:
    """Class definitions and edge cases, read by annotators and agents first. A change is a
    new version, which the editor shows again to everyone who had read the last one."""
    return guide.write(repo, user.id, body.guide)


@router.post("/guide/ack", response_model=GuideOut, summary="Acknowledge the labelling guide")
def acknowledge_guide(name: str, body: GuideAck, user: WritingUser, repo: ReadableProject) -> GuideOut:
    """Record that you read the guide; the editor stops opening it until it changes. Viewers may too."""
    return guide.acknowledge(repo, user.id, body.version)
