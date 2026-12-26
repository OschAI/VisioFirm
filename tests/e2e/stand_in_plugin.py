"""What a plugin may forbid, for the sessions that look at the pages under it."""

from fastapi import APIRouter

from visiofirm.db.repository import ProjectRepository
from visiofirm.plugins import ProjectAction, Refused, registry
from visiofirm.services import class_policy

router = APIRouter()


def class_lock(repo: ProjectRepository, _who: object) -> class_policy.ClassLock | None:
    """A class-governance plugin's rule, for the projects whose description says so."""
    said = repo.project.info().description
    if not said.startswith("Locked"):
        return None
    ask = (lambda edit: 7) if said == "Locked, ask" else None
    return class_policy.ClassLock("The class list is locked.", decided_by="the leads of the project", ask=ask)


class_policy.LOCKS.append(class_lock)

# The projects where a plugin lets everybody annotate, and nothing beyond it.
_only_annotated: set[str] = set()


def annotators_only(folder: str, _user_id: int, write: bool, action: ProjectAction | None) -> Refused | None:
    if folder not in _only_annotated or not (write or action) or action in (None, "annotate", "branch"):
        return None
    return Refused("You may only annotate here")


registry.project_authorizers.append(annotators_only)


@router.post("/dev/only-annotated/{folder}", include_in_schema=False)
def only_annotated(folder: str) -> None:
    _only_annotated.add(folder)
