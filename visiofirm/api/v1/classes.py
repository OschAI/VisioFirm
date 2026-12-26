"""A task's classes, their order, their balance, and the changes that everything labelled with one follows."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from visiofirm.accounts.access import authorise_project
from visiofirm.accounts.user import User
from visiofirm.api.deps import CurrentUser, ProjectSetup, ReadableTaskProject, TaskProject, TaskSetup
from visiofirm.api.filters import check_filters
from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.classes import (
    AskedChange,
    ClassBalance,
    ClassChange,
    ClassDelete,
    ClassesAdd,
    ClassesOrder,
    ClassesResult,
    ClassMerge,
    ClassRename,
    ClassRenameByName,
    ClassRequestOut,
)
from visiofirm.services import class_policy
from visiofirm.services.annotating import class_changes
from visiofirm.services.class_balance import class_balance as compute_balance

router = APIRouter(prefix="/projects/{name}", tags=["projects"])
# The same address: these have another tag in the API's document.
changes = APIRouter(prefix="/projects/{name}", tags=["assist"])


def _require_right(repo: ProjectRepository, user: User) -> None:
    """Class edits need the admin action. Whether the class list is locked is asked where it is written."""
    authorise_project(repo.folder, user.id, write=True, action="admin")


@router.get("/class-balance", response_model=ClassBalance, summary="Class balance and what to do about it")
def class_balance(name: str, user: CurrentUser, repo: ReadableTaskProject) -> ClassBalance:
    """Per class of one task (``?task=``, else the first): annotations, images, sizes (COCO
    small/medium/large), share and whether it is short; for video, frames and tracks; then the
    imbalance ratio and suggested next steps."""
    return compute_balance(repo)


@router.get("/classes", response_model=list[str], summary="List classes")
def list_classes(name: str, user: CurrentUser, repo: TaskProject) -> list[str]:
    return repo.classes.names()


@router.post("/classes", response_model=ClassesResult, summary="Add classes")
def add_classes(name: str, body: ClassesAdd, user: CurrentUser, repo: TaskSetup) -> ClassesResult:
    return ClassesResult(added=repo.classes.add(body.classes), classes=repo.classes.names())


@router.put("/classes", response_model=list[str], summary="Reorder classes")
def reorder_classes(name: str, body: ClassesOrder, user: CurrentUser, repo: TaskSetup) -> list[str]:
    """Every class, in the order that numbers them in a YOLO export. Rename, merge and delete are below."""
    _require_right(repo, user)
    return repo.classes.reorder(body.classes)


@changes.post(
    "/classes/requests",
    response_model=ClassRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask for a change of a locked class list",
)
def request_class_change(
    name: str, body: AskedChange, user: CurrentUser, repo: ProjectSetup
) -> ClassRequestOut:
    """Where the class list is locked for you, send the change to whoever decides on it. Nothing is changed
    until they approve. A change refused with `classes_locked` has these bodies in `context.changes`."""
    return class_policy.request_change(repo, user.id, body)


def _renamed(repo: ProjectRepository, user: User, name: str, asked: ClassRename) -> ClassChange:
    _require_right(repo, user)
    changed = class_changes.rename_class(repo, name, asked.new_name, dry_run=asked.dry_run)
    return ClassChange(changed=changed, dry_run=asked.dry_run, classes=repo.classes.names())


def _deleted(repo: ProjectRepository, user: User, asked: ClassDelete) -> ClassChange:
    _require_right(repo, user)
    changed = class_changes.delete_class(
        repo, asked.name, delete_annotations=asked.delete_annotations, dry_run=asked.dry_run
    )
    return ClassChange(changed=changed, dry_run=asked.dry_run, classes=repo.classes.names())


@changes.post("/classes/rename", response_model=ClassChange, summary="Rename a class, whatever its name")
def rename_class_by_name(
    name: str, body: ClassRenameByName, user: CurrentUser, repo: TaskSetup
) -> ClassChange:
    """Every annotation and suggestion carrying the class is relabelled. The name is in the body, so it may
    have a slash in it or be only dots, which no address can hold."""
    return _renamed(repo, user, body.name, body)


@changes.post("/classes/{class_name}/rename", response_model=ClassChange, summary="Rename a class")
def rename_class(
    name: str, class_name: str, body: ClassRename, user: CurrentUser, repo: TaskSetup
) -> ClassChange:
    """Every annotation and suggestion carrying the class is relabelled."""
    return _renamed(repo, user, class_name, body)


@changes.post("/classes/merge", response_model=ClassChange, summary="Merge classes into one")
def merge_classes(name: str, body: ClassMerge, user: CurrentUser, repo: TaskSetup) -> ClassChange:
    """Fold ``sources`` into ``target`` ("van" -> "car"); ``target`` is created if missing."""
    _require_right(repo, user)
    changed = class_changes.merge_classes(repo, body.sources, body.target, dry_run=body.dry_run)
    return ClassChange(changed=changed, dry_run=body.dry_run, classes=repo.classes.names())


@changes.post("/classes/delete", response_model=ClassChange, summary="Delete a class, whatever its name")
def delete_class_by_name(name: str, body: ClassDelete, user: CurrentUser, repo: TaskSetup) -> ClassChange:
    """Refused while annotations use the class, unless ``delete_annotations``. The name is in the body, so it
    may have a slash in it or be only dots, which no address can hold."""
    return _deleted(repo, user, body)


@changes.delete(
    "/classes/{class_name}",
    response_model=ClassChange,
    summary="Delete a class",
    dependencies=[Depends(check_filters)],
)
def delete_class(
    name: str,
    class_name: str,
    user: CurrentUser,
    repo: TaskSetup,
    delete_annotations: bool = Query(default=False, description="Also delete annotations using it."),
    dry_run: bool = Query(default=False),
) -> ClassChange:
    """Refused while annotations use the class, unless ``delete_annotations``."""
    asked = ClassDelete(name=class_name, delete_annotations=delete_annotations, dry_run=dry_run)
    return _deleted(repo, user, asked)
