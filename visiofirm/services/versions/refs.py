"""The names of commits: tags, which stay, and branches, which go on. ``main`` is there before its first commit."""

from __future__ import annotations

from typing import Literal

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.core.filenames import is_lost_in_an_address
from visiofirm.core.versions import Ref, RefKind
from visiofirm.db import Connection
from visiofirm.db.engine import atomic, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict, NotFound, ValidationFailed

MAIN = "main"
# A ref naming the empty dataset, so "diff since nothing" works before a first commit.
EMPTY_REF = "@empty"
# What a ref denotes: ``main`` with its live annotations, another branch, or a tag or commit, which are read-only.
Denoted = Literal["working", "branch", "commit"]

_NAME_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./")


def list_refs(repo: ProjectRepository, kind: str | None = None) -> list[Ref]:
    found = repo.refs.all(kind)
    if kind in (None, "branch") and not any(r.kind == "branch" and r.name == MAIN for r in found):
        found.insert(0, Ref(MAIN, "branch", None, False, None, ""))
    return found


def get_ref(repo: ProjectRepository, name: str, kind: str | None = None) -> Ref | None:
    return next((ref for ref in list_refs(repo, kind) if ref.name == name), None)


def _existing(repo: ProjectRepository, name: str, kind: RefKind) -> Ref:
    ref = get_ref(repo, name, kind)
    if ref is None:
        raise NotFound(f"{kind.title()} not found", name=name)
    return ref


def head(repo: ProjectRepository, branch: str = MAIN) -> str | None:
    ref = get_ref(repo, branch, "branch")
    return ref.commit_sha if ref else None


def validate_name(name: str) -> str:
    name = name.strip()
    odd = name.startswith(("/", ".")) or ".." in name or is_lost_in_an_address(name)
    if not name or len(name) > 120 or set(name) - _NAME_OK or odd:
        raise ValidationFailed("Ref names use letters, digits, '-', '_', '.', '/'", name=name)
    return name


def resolve(repo: ProjectRepository, ref: str | None) -> tuple[Denoted, str | None]:
    """What a branch, tag or commit name denotes, and its commit."""
    if not ref or ref == MAIN:
        return "working", head(repo)
    if ref == EMPTY_REF:
        return "commit", None
    branch = get_ref(repo, ref, "branch")
    if branch is not None:
        return "branch", branch.commit_sha
    tag = get_ref(repo, ref, "tag")
    if tag is not None:
        return "commit", tag.commit_sha
    return "commit", repo.commits.get(ref).sha


def name_commit(
    repo: ProjectRepository, name: str, kind: RefKind, sha: str | None, *, protected: bool = False
) -> Ref:
    """A new branch or tag; refused if the name is taken, also by someone at the same moment."""
    if not repo.refs.add(name, kind, sha, user_id=current_actor().user_id, protected=protected):
        raise Conflict(f"{kind.title()} already exists", **{kind: name})
    events.emit(f"{kind}.created", project_id=repo.project_id, target=name, commit=sha)
    return _existing(repo, name, kind)


def _give_main_a_row(repo: ProjectRepository) -> None:
    repo.refs.add(MAIN, "branch", None, user_id=current_actor().user_id)


def hold_branches(conn: Connection, repo: ProjectRepository, *names: str) -> None:
    """Keep others from writing, committing or merging these branches until the transaction ends."""
    if MAIN in names:
        _give_main_a_row(repo)
    repo.refs.lock(conn, "branch", names)


def create_tag(repo: ProjectRepository, name: str, ref: str | None = None, *, protected: bool = False) -> Ref:
    name = validate_name(name)
    if get_ref(repo, name, "tag") is not None:
        raise Conflict("Tag already exists", tag=name)
    _, sha = resolve(repo, ref)
    if not sha:
        raise ValidationFailed("Nothing to tag: commit first", ref=ref or MAIN)
    return name_commit(repo, name, "tag", sha, protected=protected)


def delete_ref(repo: ProjectRepository, name: str, kind: RefKind, *, force: bool = False) -> None:
    if kind == "branch" and name == MAIN:
        raise ValidationFailed("main cannot be deleted")
    with atomic(), transaction() as conn:
        repo.refs.lock(conn, kind, [name])
        if _existing(repo, name, kind).protected and not force:
            raise ValidationFailed(f"Protected {kind}s cannot be deleted", name=name)
        repo.refs.delete(name, kind)
    events.emit(f"{kind}.deleted", project_id=repo.project_id, target=name)


def set_protected(repo: ProjectRepository, name: str, kind: RefKind, protected: bool) -> Ref:
    with atomic(), transaction() as conn:
        if kind == "branch" and name == MAIN:
            _give_main_a_row(repo)
        repo.refs.lock(conn, kind, [name])
        _existing(repo, name, kind)
        repo.refs.protect(name, kind, protected)
        return _existing(repo, name, kind)


def count_refs(repo: ProjectRepository) -> dict[str, int]:
    return {
        "commits": repo.commits.count(),
        "branches": len(list_refs(repo, "branch")),
        "tags": len(list_refs(repo, "tag")),
    }
