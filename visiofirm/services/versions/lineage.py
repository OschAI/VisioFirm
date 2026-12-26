"""Which commits come before one, and where two part."""

from __future__ import annotations

from collections import deque

from visiofirm.core.versions import Commit
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.versions.refs import resolve


def log(repo: ProjectRepository, ref: str | None = None, *, limit: int = 100) -> list[Commit]:
    """Commits reachable from a ref, newest first (first-parent and merge parents)."""
    _, sha = resolve(repo, ref)
    by_sha = repo.commits.by_sha()
    seen: dict[str, Commit] = {}
    waiting = deque([sha] if sha else [])
    while waiting and len(seen) < limit:
        found = by_sha.get(waiting.popleft())
        if found is None or found.sha in seen:
            continue
        seen[found.sha] = found
        waiting.extend(parent for parent in (found.parent, found.merge_parent) if parent)
    return sorted(seen.values(), key=lambda commit: commit.created_at, reverse=True)


def merge_base(repo: ProjectRepository, a: str | None, b: str | None) -> str | None:
    """The newest commit that both come from."""
    if not a or not b:
        return None
    theirs = {commit.sha for commit in log(repo, b, limit=100_000)}
    return next((commit.sha for commit in log(repo, a, limit=100_000) if commit.sha in theirs), None)
