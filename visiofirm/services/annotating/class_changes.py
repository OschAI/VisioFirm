"""Renaming, merging and deleting classes, with what is drawn of them.

Whoever changes a class does it here: this is where the audit trail and the webhooks hear of it. With
``dry_run`` nothing is changed or told: a change that would be refused is refused, else the answer is how
many objects it would change.
"""

from __future__ import annotations

from collections.abc import Sequence

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.schema.class_names import class_name


def rename_class(repo: ProjectRepository, old: str, new: str, *, dry_run: bool = False) -> int:
    """Give a class another name; returns how many objects were relabelled."""
    changed = repo.classes.rename(old, new, dry_run=dry_run)
    if not dry_run:
        to = class_name(new)
        events.emit("class.renamed", project_id=repo.project_id, target=old, to=to, changed=changed)
    return changed


def merge_classes(
    repo: ProjectRepository, sources: Sequence[str], target: str, *, dry_run: bool = False
) -> int:
    """Fold some classes into one; returns how many objects were relabelled."""
    target = class_name(target)
    folded = [name for name in dict.fromkeys(sources) if name != target]
    if dry_run or not folded:
        return repo.classes.merge(folded, target, dry_run=True)
    with repo.project_scope.changing():
        repo.saves.lock_then_record(lambda: repo.classes.holders(folded), "edited")
        changed = repo.classes.merge(folded, target)
    events.emit("class.merged", project_id=repo.project_id, target=target, sources=folded, changed=changed)
    return changed


def delete_class(
    repo: ProjectRepository, name: str, *, delete_annotations: bool = False, dry_run: bool = False
) -> int:
    """Remove a class, and its objects when told to; returns how many were deleted."""
    if dry_run:
        return repo.classes.delete(name, delete_annotations=delete_annotations, dry_run=True)
    with repo.project_scope.changing_objects():
        images, sets = repo.classes.holders([name])
        removed = repo.classes.delete(name, delete_annotations=delete_annotations)
        repo.saves.record_many(images, "edited", set_ids=sets)
    events.emit("class.deleted", project_id=repo.project_id, target=name, changed=removed)
    return removed
