"""Who may do what to branches and tags.

Branches beyond ``main``, merge requests and protected refs need a plugin
that enables them; the core has commits, tags, history and diffs. Checks live here so
the REST routes and the agent tools enforce the same rules.
"""

from __future__ import annotations

from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, NotFound
from visiofirm.plugins import require_feature
from visiofirm.services import versioning


def require_branch_write(repo: ProjectRepository, branch: str) -> None:
    require_feature("branches", "Dataset branches")
    ref = versioning.get_ref(repo, branch, "branch")
    if ref is None:
        raise NotFound("Branch not found", branch=branch)
    if ref.protected:
        raise AuthorizationFailed("Protected branches change only through merge requests", branch=branch)


def require_tag_change(repo: ProjectRepository, name: str) -> None:
    ref = versioning.get_ref(repo, name, "tag")
    if ref is not None and ref.protected:
        raise AuthorizationFailed("Protected tags cannot be moved or deleted", tag=name)
