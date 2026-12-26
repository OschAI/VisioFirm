"""Dataset versions: commits, history, tags and diffs.

Plugins can add branches beyond ``main`` under the same prefix.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from visiofirm.api.deps import CurrentUser, Projects, ProjectToConfigure, open_ref_to_write
from visiofirm.schemas.base import Deleted
from visiofirm.schemas.versions import CommitIn, CommitOut, RefOut, TagIn, VersionStatus
from visiofirm.services.versions import committing, comparing, lineage, policy, reading, refs
from visiofirm.services.versions.policy import require_commit, require_tag_change

router = APIRouter(prefix="/projects/{name}/versions", tags=["versions"])


@router.get("", response_model=VersionStatus, summary="Versioning status of a branch")
def status_of(
    name: str, user: CurrentUser, repo: Projects, branch: str = Query(default="main")
) -> VersionStatus:
    totals = refs.count_refs(repo)
    return VersionStatus(
        branch=branch,
        head=refs.head(repo, branch),
        uncommitted_images=reading.uncommitted(repo, branch),
        **totals,
    )


@router.post("/commits", response_model=CommitOut, status_code=status.HTTP_201_CREATED, summary="Commit")
def create_commit(name: str, body: CommitIn, user: CurrentUser) -> CommitOut:
    """Snapshot the branch's annotations (``main``: the live annotations)."""
    repo = open_ref_to_write(name, user, body.branch)
    require_commit(repo, body.branch, user.id)
    found = committing.commit(repo, body.message, branch=body.branch, allow_empty=body.allow_empty)
    return CommitOut.model_validate(found.as_dict())


@router.get("/commits", response_model=list[CommitOut], summary="History")
def history(
    name: str,
    user: CurrentUser,
    repo: Projects,
    ref: str | None = Query(default=None, description="Branch, tag or commit (default: main)."),
    limit: int = Query(default=100, ge=1, le=10_000),
) -> list[CommitOut]:
    return [CommitOut.model_validate(c.as_dict()) for c in lineage.log(repo, ref, limit=limit)]


@router.get("/commits/{sha}", response_model=CommitOut, summary="One commit")
def get_commit(name: str, sha: str, user: CurrentUser, repo: Projects) -> CommitOut:
    return CommitOut.model_validate(repo.commits.get(sha).as_dict())


@router.get("/refs", response_model=list[RefOut], summary="Branches and tags")
def list_refs(
    name: str, user: CurrentUser, repo: Projects, kind: str | None = Query(default=None)
) -> list[RefOut]:
    return [RefOut.model_validate(r.as_dict()) for r in refs.list_refs(repo, kind)]


@router.post("/tags", response_model=RefOut, status_code=status.HTTP_201_CREATED, summary="Tag a version")
def create_tag(name: str, body: TagIn, user: CurrentUser, repo: Projects) -> RefOut:
    """A tag names a commit forever; export from it for a reproducible dataset."""
    made = policy.create_tag(repo, body.name, body.ref, protected=body.protected)
    return RefOut.model_validate(made.as_dict())


@router.delete("/tags/{tag:path}", response_model=Deleted, summary="Delete a tag")
def delete_tag(name: str, tag: str, user: CurrentUser, repo: ProjectToConfigure) -> Deleted:
    require_tag_change(repo, tag)
    refs.delete_ref(repo, tag, "tag")
    return Deleted(deleted=1)


@router.get("/diff", summary="What changed between two versions")
def diff(
    name: str,
    user: CurrentUser,
    repo: Projects,
    from_ref: str | None = Query(default=None, alias="from", description="Default: main's head commit."),
    to_ref: str | None = Query(default=None, alias="to", description="Default: main's working tree."),
    limit: int = Query(default=200, ge=0, le=5000, description="Images described in detail."),
) -> dict[str, object]:
    """Per image: annotations added, removed, relabelled ("van -> car") and moved."""
    if from_ref is None:
        from_ref = refs.head(repo) or refs.EMPTY_REF
    return comparing.diff(repo, from_ref, to_ref, detail_limit=limit)
