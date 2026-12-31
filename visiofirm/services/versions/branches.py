"""Starting a branch, and saving an image on one."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.core.versions import EMPTY, Ref, canonical
from visiofirm.db.engine import atomic, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.services.annotation_checks import carried, check_whole
from visiofirm.services.versions.committing import commit
from visiofirm.services.versions.contents import image_key, read_commit
from visiofirm.services.versions.reading import of_image
from visiofirm.services.versions.refs import (
    MAIN,
    get_ref,
    hold_branches,
    name_commit,
    resolve,
    validate_name,
)


def write_branch(
    repo: ProjectRepository, branch: str, image_id: int, annotations: Sequence[Annotation]
) -> str:
    """Save one image's annotations on a branch's overlay.

    A branch holds no suggestions: one sent with a confidence is an annotation, as in a save on main.
    """
    if branch == MAIN:
        raise ValidationFailed("main is written through the normal annotation endpoints")
    with atomic(), transaction() as conn:
        hold_branches(conn, repo, branch)
        ref = get_ref(repo, branch, "branch")
        if ref is None:
            raise NotFound("Branch not found", branch=branch)
        repo.project_scope.hold_images(conn, [image_id])
        key = image_key(repo.images.get(image_id).path)
        found = read_commit(repo, "branch", branch, ref.commit_sha, key)

        def there(image_ids: Collection[int]) -> dict[int, list[Annotation]]:
            on_main = carried(repo, image_ids).get(image_id, [])
            return {image_id: [*of_image(repo, found, key), *on_main]}

        annotations = [replace(a, confidence=None) for a in annotations]
        check_whole(repo, {image_id: annotations}, there=there)
        if (bound := repo.bound_task) is not None:
            # The image's other tasks keep what the branch holds for them.
            others = [a for a in of_image(repo, found, key) if a.task_id != bound.task_id]
            annotations = [*others, *annotations]
        content = canonical(annotations, repo.tasks.current().task_id) if annotations else []
        (digest,) = repo.blobs.store([content])
        changed = digest if digest != found.committed.get(key, EMPTY) else None
        repo.refs.save(conn, branch, image_id, changed, user_id=current_actor().user_id)
    events.emit("branch.written", project_id=repo.project_id, target=f"{branch}:{key}", blob=digest)
    return digest


def create_branch(repo: ProjectRepository, name: str, start: str | None = None) -> Ref:
    """A new branch at ``start`` (default: ``main``'s head, committing nothing)."""
    name = validate_name(name)
    if name == MAIN or get_ref(repo, name, "branch") is not None:
        raise Conflict("Branch already exists", branch=name)
    kind, sha = resolve(repo, start)
    if kind == "working" and sha is None:
        # main has never been committed: branch from a first snapshot of it.
        sha = commit(repo, "Initial snapshot", allow_empty=True).sha
    return name_commit(repo, name, "branch", sha)
