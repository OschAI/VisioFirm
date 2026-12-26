"""Who may annotate and who may review the images of a project."""

from __future__ import annotations

from visiofirm.accounts.access import authorise_project, may_work_on
from visiofirm.db.organisations import get_organisation_store
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import QueueKind
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed


def can_review(repo: ProjectRepository, user_id: int) -> bool:
    """Reviewing -- accepting, rejecting, merging passes -- is a permission a plugin may refuse."""
    try:
        authorise_project(repo.folder, user_id, write=True, action="review")
    except AuthorizationFailed:
        return False
    return True


def require_reviewer(repo: ProjectRepository, user_id: int) -> None:
    if not can_review(repo, user_id):
        raise AuthorizationFailed("Reviewing needs the review permission on this project")


def _members(repo: ProjectRepository) -> dict[str, int]:
    accounts = get_organisation_store()
    record = accounts.project_record(repo.folder)
    if record is None:
        raise NotFound("Project not found", project=repo.folder)
    return {m.username: m.user_id for m in accounts.members(record.org_id)}


def annotators(repo: ProjectRepository) -> list[str]:
    """Who may be given images to annotate: members who can change the project, and see it if it is private."""
    return [name for name, user_id in _members(repo).items() if may_work_on(repo.folder, user_id, "annotate")]


def people(repo: ProjectRepository, usernames: list[str], kind: QueueKind) -> list[int]:
    """Members of the project's organisation who may do the task."""
    members = _members(repo)
    found: list[int] = []
    for username in dict.fromkeys(usernames):
        user_id = members.get(username)
        if user_id is None:
            raise ValidationFailed("Not a member of this project's workspace", user=username)
        if not may_work_on(repo.folder, user_id, kind):
            raise ValidationFailed(f"{username} may not {kind} images in this project", user=username)
        found.append(user_id)
    return found
