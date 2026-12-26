"""Making commits."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import JsonValue

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.core.versions import Commit, Content
from visiofirm.db.engine import at_one_moment, atomic, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.services.versions.contents import Version, contents_of, read_commit
from visiofirm.services.versions.reading import read
from visiofirm.services.versions.refs import MAIN, get_ref, head, hold_branches
from visiofirm.services.versions.tasks import VersionTasks, completed, packed, tasks_now


@dataclass(frozen=True, slots=True)
class Merged:
    """What a merge makes of the branch it goes to."""

    version: Version
    sources: list[VersionTasks]
    parent: str | None  # the head that was merged
    write: Callable[[], None] | None  # brings the project to it, when that is main


@dataclass(frozen=True, slots=True)
class _Next:
    """A commit about to be made."""

    parent: str | None
    unchanged: bool  # it has the parent's images
    packed: bytes
    stats: dict[str, JsonValue]


def _next(repo: ProjectRepository, branch: str, merged: Merged | None) -> _Next:
    with at_one_moment():
        now = read(repo, branch) if merged is None else merged.version
        before = read_commit(repo, "commit", None, now.sha, None).images if now.sha else None
        blobs = contents_of(repo, now, only=now.images.values())
        today = tasks_now(repo, archived=True)
        sources = [*(merged.sources if merged else ()), today]
        tasks = completed(now.tasks or tasks_now(repo), blobs.values(), sources)
    repo.blobs.store(now.live.values())
    stats = _stats(now.images, before, blobs)
    return _Next(now.sha, before == now.images, packed(now.images, tasks), stats)


def _stats(
    images: Mapping[str, str], parent: Mapping[str, str] | None, blobs: Mapping[str, Content]
) -> dict[str, JsonValue]:
    per_class = Counter(str(item["label"]) for digest in images.values() for item in blobs.get(digest, []))
    stats: dict[str, JsonValue] = {
        "images": len(images),
        "annotations": per_class.total(),
        "classes": dict(per_class),
    }
    if parent is not None:
        stats["images_changed"] = sum(images.get(k) != parent.get(k) for k in images.keys() | parent.keys())
    return stats


def commit(
    repo: ProjectRepository,
    message: str,
    *,
    branch: str = MAIN,
    allow_empty: bool = False,
    merged: Merged | None = None,
) -> Commit:
    """Snapshot a branch's current state, or a merge's, as a new commit and advance the branch."""
    if branch != MAIN and get_ref(repo, branch, "branch") is None:
        raise NotFound("Branch not found", branch=branch)
    # A branch is read once it is held. Nothing holds main's annotations: they are read before, at one moment.
    found = _next(repo, branch, None) if branch == MAIN and merged is None else None
    with atomic(), transaction() as conn:
        hold_branches(conn, repo, branch)
        created = datetime.now(UTC)  # after what it waited for
        if merged is not None and merged.write is not None:
            merged.write()
        found = found or _next(repo, branch, merged)
        if found.unchanged and not allow_empty and merged is None:
            raise ValidationFailed("Nothing to commit: the annotations match the last commit", branch=branch)
        if head(repo, branch) != found.parent:
            raise Conflict("Someone else committed at the same time: try again", branch=branch)
        made = _named(found, branch, message, merged.parent if merged else None, created)
        repo.commits.add(conn, made, found.packed)
        if branch != MAIN:
            # What was saved on it was relative to the old head; the new head contains it.
            repo.refs.forget_saved(conn, branch)
        repo.refs.advance(conn, branch, made.sha)
    events.emit(
        "commit.created",
        project_id=repo.project_id,
        target=made.sha,
        branch=branch,
        message=message,
        stats=found.stats,
    )
    return repo.commits.get(made.sha)


def _named(found: _Next, branch: str, message: str, merge_parent: str | None, created: datetime) -> Commit:
    """The commit by its content, its parents, and who made it when."""
    who = current_actor()
    named_by = [
        found.parent or "",
        merge_parent or "",
        hashlib.sha256(found.packed).hexdigest(),
        message,
        str(who.user_id),
        created.isoformat(),
    ]
    return Commit(
        sha=hashlib.sha1("\0".join(named_by).encode()).hexdigest(),
        parent=found.parent,
        merge_parent=merge_parent,
        branch=branch,
        message=message,
        author_id=who.user_id,
        origin=who.origin,
        created_at=created.isoformat(),
        stats=found.stats,
    )
