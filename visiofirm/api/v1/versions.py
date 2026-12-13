"""Dataset versions: commits, history, tags and diffs.

Plugins can add branches beyond ``main`` under the same prefix.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from visiofirm.api.deps import CurrentUser, Projects, authorise_project
from visiofirm.plugins import require_feature
from visiofirm.schemas import CommitIn, CommitOut, Deleted, RefOut, TagIn, VersionStatus
from visiofirm.services import versioning
from visiofirm.services.versioning_policy import require_branch_write, require_tag_change

router = APIRouter(prefix="/projects/{name}/versions", tags=["versions"])


@router.get("", response_model=VersionStatus, summary="Versioning status of a branch")
async def status_of(
    name: str, user: CurrentUser, repo: Projects, branch: str = Query(default="main")
) -> VersionStatus:
    totals = versioning.counts(repo)
    return VersionStatus(
        branch=branch,
        head=versioning.head(repo, branch),
        uncommitted_images=versioning.uncommitted(repo, branch),
        **totals,
    )


@router.post("/commits", response_model=CommitOut, status_code=status.HTTP_201_CREATED, summary="Commit")
async def create_commit(name: str, body: CommitIn, user: CurrentUser, repo: Projects) -> CommitOut:
    """Snapshot the branch's annotations (``main``: the live annotations)."""
    if body.branch != versioning.MAIN:
        require_branch_write(repo, body.branch)
    else:
        ref = versioning.get_ref(repo, versioning.MAIN, "branch")
        if ref is not None and ref.protected:
            authorise_project(repo.folder, user.id, write=True, action="admin")
    found = versioning.commit(repo, body.message, branch=body.branch, allow_empty=body.allow_empty)
    return CommitOut(**found.as_dict())


@router.get("/commits", response_model=list[CommitOut], summary="History")
async def history(
    name: str,
    user: CurrentUser,
    repo: Projects,
    ref: str | None = Query(default=None, description="Branch, tag or commit (default: main)."),
    limit: int = Query(default=100, ge=1, le=10_000),
) -> list[CommitOut]:
    return [CommitOut(**c.as_dict()) for c in versioning.log(repo, ref, limit=limit)]


@router.get("/commits/{sha}", response_model=CommitOut, summary="One commit")
async def get_commit(name: str, sha: str, user: CurrentUser, repo: Projects) -> CommitOut:
    return CommitOut(**versioning.get_commit(repo, sha).as_dict())


@router.get("/refs", response_model=list[RefOut], summary="Branches and tags")
async def list_refs(
    name: str, user: CurrentUser, repo: Projects, kind: str | None = Query(default=None)
) -> list[RefOut]:
    return [RefOut(**r.as_dict()) for r in versioning.refs(repo, kind)]


@router.post("/tags", response_model=RefOut, status_code=status.HTTP_201_CREATED, summary="Tag a version")
async def create_tag(name: str, body: TagIn, user: CurrentUser, repo: Projects) -> RefOut:
    """A tag names a commit forever; export from it for a reproducible dataset."""
    if body.protected:
        require_feature("protected_refs", "Protected tags")
    return RefOut(**versioning.create_tag(repo, body.name, body.ref, protected=body.protected).as_dict())


@router.delete("/tags/{tag:path}", response_model=Deleted, summary="Delete a tag")
async def delete_tag(name: str, tag: str, user: CurrentUser, repo: Projects) -> Deleted:
    require_tag_change(repo, tag)
    versioning.delete_ref(repo, tag, "tag")
    return Deleted(deleted=1)


@router.get("/diff", summary="What changed between two versions")
async def diff(
    name: str,
    user: CurrentUser,
    repo: Projects,
    from_ref: str | None = Query(default=None, alias="from", description="Default: main's head commit."),
    to_ref: str | None = Query(default=None, alias="to", description="Default: main's working tree."),
    limit: int = Query(default=200, ge=0, le=5000, description="Images described in detail."),
) -> dict:
    """Per image: annotations added, removed, relabelled ("van -> car") and moved."""
    if from_ref is None:
        from_ref = versioning.head(repo) or versioning.EMPTY_REF
    return versioning.diff(repo, from_ref, to_ref, detail_limit=limit)
