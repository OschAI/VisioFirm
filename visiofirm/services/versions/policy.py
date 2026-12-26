"""Who may do what to branches and tags.

Branches beyond ``main``, merge requests and protected refs need a plugin
that enables them; the core has commits, tags, history and diffs. Checks live here so
the REST routes and the agent tools enforce the same rules.
"""

from __future__ import annotations

from visiofirm.accounts.access import authorise_project
from visiofirm.core.versions import Ref
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, NotFound
from visiofirm.plugins import ProjectAction, require_feature
from visiofirm.services.versions import refs


def write_to(ref: str | None) -> ProjectAction | None:
    """What a write that goes to ``ref`` is named to the plugins: one that protects main lets branches through."""
    return "branch" if ref and ref != refs.MAIN else None


def require_branch_write(repo: ProjectRepository, branch: str) -> None:
    require_feature("branches", "Dataset branches")
    ref = refs.get_ref(repo, branch, "branch")
    if ref is None:
        raise NotFound("Branch not found", branch=branch)
    if ref.protected:
        raise AuthorizationFailed("Protected branches change only through merge requests", branch=branch)


def require_commit(repo: ProjectRepository, branch: str, user_id: int) -> None:
    """Refuse a commit to a branch the caller may not write, or to a protected main but by an administrator."""
    if branch != refs.MAIN:
        require_branch_write(repo, branch)
        return
    main = refs.get_ref(repo, refs.MAIN, "branch")
    if main is not None and main.protected:
        authorise_project(repo.folder, user_id, write=True, action="admin")


def create_tag(repo: ProjectRepository, name: str, ref: str | None = None, *, protected: bool = False) -> Ref:
    if protected:
        require_feature("protected_refs", "Protected tags")
    return refs.create_tag(repo, name, ref, protected=protected)


def require_tag_change(repo: ProjectRepository, name: str) -> None:
    ref = refs.get_ref(repo, name, "tag")
    if ref is not None and ref.protected:
        raise AuthorizationFailed("Protected tags cannot be moved or deleted", tag=name)
