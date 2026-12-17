"""Operations an agent (or a careful person) needs beyond plain CRUD.

Detection on one image with any prompt, review flags, similarity search, the
labelling guide, class rename/merge/delete, and undoing an agent session.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, status

from visiofirm import events
from visiofirm.api.deps import (
    CurrentUser,
    Jobs,
    Projects,
    ReadableProject,
    TaskProject,
    WritingUser,
    authorise_project,
)
from visiofirm.api.v1.annotations import image_id_of
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.models.user import User
from visiofirm.schemas import (
    AnnotationOut,
    ClassChange,
    ClassMerge,
    ClassRename,
    DetectOut,
    DetectRequest,
    FlagIn,
    FlagOut,
    FlagResolve,
    GuideAck,
    GuideOut,
    JobStatus,
    LabelingGuide,
    SimilarImage,
    SimilarityQuery,
    UndoRequest,
    UndoResult,
)
from visiofirm.services import annotating, guide
from visiofirm.services.class_policy import check_class_change
from visiofirm.storage import local_path

router = APIRouter(prefix="/projects/{name}", tags=["assist"])


# ------------------------------------------------------------------- detection
@router.post("/images/{filename}/detect", response_model=DetectOut, summary="Detect objects in one image now")
def detect_one(
    name: str, filename: str, body: DetectRequest, user: CurrentUser, repo: TaskProject
) -> DetectOut:
    """Run the detector on this image with any prompt and return what it finds.

    Nothing is stored unless ``save_as_predictions``: try a prompt on a few
    images, look at the results, then run the batch with the prompt that worked.
    """
    from visiofirm.services.detect import detect, prompting

    image_id = image_id_of(repo, name, filename)
    record = repo.require_image_by_id(image_id)
    plan = prompting(repo.classes(), only=body.classes, prompt_map=body.prompt_map, prompt=body.prompt)
    found = detect(
        local_path(record.path),
        repo.task.type,
        plan,
        mode=body.mode,
        model=body.model,
        box_threshold=body.box_threshold,
        device=body.device,
    )
    saved = 0
    if body.save_as_predictions:
        model_used = (found[0].origin or "").split(":", 1)[-1] if found else ""
        saved, _ = annotating.put_predictions(
            repo,
            image_id,
            found,
            origin=found[0].origin if found else None,
            run_kind="detect",
            run_model=model_used or body.model,
            run_parameters={
                "mode": body.mode,
                "model": body.model,
                "box_threshold": body.box_threshold,
                "prompt": body.prompt,
                "classes": body.classes,
                "prompt_map": body.prompt_map,
            },
        )
    return DetectOut(
        image=Path(record.path).name,
        detections=[AnnotationOut.from_domain(a) for a in found],
        saved=saved,
    )


# ----------------------------------------------------------------------- flags
def _flag_out(repo: ProjectRepository, row: dict[str, Any]) -> FlagOut:
    try:
        image = Path(repo.require_image_by_id(row["image_id"]).path).name
    except NotFound:  # the image was deleted after it was flagged
        image = None
    return FlagOut(**{k: v for k, v in row.items() if k in FlagOut.model_fields}, image=image)


@router.post(
    "/images/{filename}/flags",
    response_model=FlagOut,
    status_code=status.HTTP_201_CREATED,
    summary="Flag an image or annotation for human review",
)
async def raise_flag(name: str, filename: str, body: FlagIn, user: CurrentUser, repo: Projects) -> FlagOut:
    row = annotating.flag(repo, image_id_of(repo, name, filename), body.reason, body.annotation_id)
    return _flag_out(repo, row)


@router.get("/flags", response_model=list[FlagOut], summary="Review flags")
async def list_flags(
    name: str,
    user: CurrentUser,
    repo: Projects,
    open_only: bool = Query(default=True, alias="open"),
    image: str | None = Query(default=None),
) -> list[FlagOut]:
    rows = annotating.flags(
        repo, open_only=open_only, image_id=image_id_of(repo, name, image) if image else None
    )
    return [_flag_out(repo, r) for r in rows]


@router.post("/flags/{flag_id}/resolve", response_model=FlagOut, summary="Resolve a review flag")
async def resolve_flag(
    name: str, flag_id: int, body: FlagResolve, user: CurrentUser, repo: Projects
) -> FlagOut:
    return _flag_out(repo, annotating.resolve_flag(repo, flag_id, body.resolution))


# ------------------------------------------------------------------ similarity
@router.post(
    "/similarity/index",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Compute CLIP embeddings for the project's images",
)
async def build_index(name: str, user: CurrentUser, repo: Projects, jobs: Jobs) -> JobStatus:
    from visiofirm.services.similarity import embed_project

    job = jobs.submit(
        "embed",
        f"embed:{name}",
        lambda handle: {"embedded": embed_project(repo, progress=handle.progress)},
        project=repo.folder,
    )
    return JobStatus(**job.snapshot())


@router.post("/similarity/search", response_model=list[SimilarImage], summary="Find similar images")
def similar(name: str, body: SimilarityQuery, user: CurrentUser, repo: Projects) -> list[SimilarImage]:
    """By example image or by text ("a forklift carrying pallets")."""
    from visiofirm.services.similarity import search

    image_id = image_id_of(repo, name, body.image) if body.image else None
    hits = search([repo.project_id], image_id=image_id, text=body.text, k=body.k)
    return [SimilarImage(image=Path(h["path"]).name, image_id=h["image_id"], score=h["score"]) for h in hits]


# ----------------------------------------------------------------------- guide
@router.get("/guide", response_model=GuideOut, summary="The labelling guide")
async def get_guide(name: str, user: CurrentUser, repo: Projects) -> GuideOut:
    """Its text and version, and whether you have acknowledged that version."""
    return guide.read(repo, user.id)


@router.put("/guide", response_model=GuideOut, summary="Replace the labelling guide")
async def put_guide(name: str, body: LabelingGuide, user: CurrentUser, repo: Projects) -> GuideOut:
    """Class definitions and edge cases, read by annotators and agents first. A change is a
    new version, which the editor shows again to everyone who had read the last one."""
    return guide.write(repo, user.id, body.guide)


@router.post("/guide/ack", response_model=GuideOut, summary="Acknowledge the labelling guide")
async def acknowledge_guide(name: str, body: GuideAck, user: WritingUser, repo: ReadableProject) -> GuideOut:
    """Record that you read the guide; the editor stops opening it until it changes. Viewers may too."""
    return guide.acknowledge(repo, user.id, body.version)


# --------------------------------------------------------------------- classes
def _class_gate(repo: ProjectRepository, user: User, action: str, payload: dict[str, Any]) -> None:
    """Class edits need the admin action, and a plugin may route them to approval."""
    authorise_project(repo.folder, user.id, write=True, action="admin")

    check_class_change(repo, action, payload)


@router.post("/classes/{class_name}/rename", response_model=ClassChange, summary="Rename a class")
async def rename_class(
    name: str, class_name: str, body: ClassRename, user: CurrentUser, repo: TaskProject
) -> ClassChange:
    """Every annotation and prediction carrying the class is relabelled."""
    if body.dry_run:
        usage = (
            repo.class_usage(class_name)
            if class_name in repo.classes()
            else {"annotations": 0, "predictions": 0}
        )
        return ClassChange(
            changed=usage["annotations"] + usage["predictions"], dry_run=True, classes=repo.classes()
        )
    _class_gate(repo, user, "rename", {"from": class_name, "to": body.new_name})
    changed = repo.rename_class(class_name, body.new_name)
    events.emit(
        "class.renamed", project_id=repo.project_id, target=class_name, to=body.new_name, changed=changed
    )
    return ClassChange(changed=changed, classes=repo.classes())


@router.post("/classes/merge", response_model=ClassChange, summary="Merge classes into one")
async def merge_classes(name: str, body: ClassMerge, user: CurrentUser, repo: TaskProject) -> ClassChange:
    """Fold ``sources`` into ``target`` ("van" -> "car"); ``target`` is created if missing."""
    if body.dry_run:
        changed = sum(sum(repo.class_usage(s).values()) for s in body.sources if s in repo.classes())
        return ClassChange(changed=changed, dry_run=True, classes=repo.classes())
    _class_gate(repo, user, "merge", {"sources": body.sources, "target": body.target})
    changed = annotating.merge_classes(repo, body.sources, body.target)
    events.emit(
        "class.merged", project_id=repo.project_id, target=body.target, sources=body.sources, changed=changed
    )
    return ClassChange(changed=changed, classes=repo.classes())


@router.delete("/classes/{class_name}", response_model=ClassChange, summary="Delete a class")
async def delete_class(
    name: str,
    class_name: str,
    user: CurrentUser,
    repo: TaskProject,
    delete_annotations: bool = Query(default=False, description="Also delete annotations using it."),
    dry_run: bool = Query(default=False),
) -> ClassChange:
    """Refused while annotations use the class, unless ``delete_annotations``."""
    if dry_run:
        usage = repo.class_usage(class_name)
        return ClassChange(
            changed=usage["annotations"] + usage["predictions"], dry_run=True, classes=repo.classes()
        )
    _class_gate(repo, user, "delete", {"name": class_name, "delete_annotations": delete_annotations})
    changed = annotating.delete_class(repo, class_name, delete_annotations=delete_annotations)
    events.emit("class.deleted", project_id=repo.project_id, target=class_name, changed=changed)
    return ClassChange(changed=changed, classes=repo.classes())


# ------------------------------------------------------------------------ undo
@router.post(
    "/agent-sessions/{session_id}/undo",
    response_model=UndoResult,
    summary="Undo what an agent session changed",
)
async def undo_agent(
    name: str, session_id: str, body: UndoRequest, user: CurrentUser, repo: Projects
) -> UndoResult:
    """Every image the session touched goes back to how it was before.

    Images a person edited after the agent are skipped (and listed) unless
    ``force``, so undoing an agent never silently throws away human work.
    """
    return UndoResult(**annotating.undo_session(repo, session_id, dry_run=body.dry_run, force=body.force))
