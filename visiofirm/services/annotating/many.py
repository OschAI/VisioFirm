"""Deleting or relabelling every annotation that a scope matches."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from typing_extensions import TypedDict

from visiofirm import events
from visiofirm.core.fields import (
    dump_values,
    load_values,
    reconcile_values,
)
from visiofirm.db.annotation_scope import AnnotationScope, Kind
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationHead
from visiofirm.schema.class_names import named
from visiofirm.services.annotating import rejecting
from visiofirm.services.annotating.locking import changing
from visiofirm.services.annotating.records import Summary, log_edit, summed_up
from visiofirm.services.annotation_checks import (
    check_relabel,
)
from visiofirm.services.track_links import dropping_emptied


class Deleted(TypedDict, total=False):
    dry_run: bool
    by_class: dict[str, int]
    images: list[str]
    would_delete: int
    deleted: int


class Relabelled(TypedDict, total=False):
    dry_run: bool
    by_class: dict[str, int]
    images: list[str]
    would_relabel: int
    relabelled: int
    to: str


def clear(
    repo: ProjectRepository, wanted: AnnotationScope, *, kind: Kind = "all", dry_run: bool = False
) -> int:
    """:func:`delete_many` for ``DELETE .../annotations``, which tells its own event; how many (would) go."""
    if dry_run:
        return len(_going(repo, wanted, kind))
    deleted, _ = _delete(repo, wanted, kind)
    return deleted


def delete_many(
    repo: ProjectRepository, wanted: AnnotationScope, *, kind: Kind = "all", dry_run: bool = False
) -> Deleted:
    """Delete every annotation and/or prediction the scope matches, in one undoable step."""
    if dry_run:
        found = _going(repo, wanted, kind)
        summary = summed_up(repo, found)
        return {
            "dry_run": True,
            "would_delete": len(found),
            "by_class": summary.by_class,
            "images": summary.images,
        }
    deleted, summary = _delete(repo, wanted, kind)
    events.emit("annotations.deleted", project_id=repo.project_id, count=deleted, by_class=summary.by_class)
    return {"deleted": deleted, "by_class": summary.by_class, "images": summary.images}


def _going(repo: ProjectRepository, wanted: AnnotationScope, kind: Kind) -> list[AnnotationHead]:
    """What a deletion would take now, refused as it would be."""
    found = repo.annotations.matching(wanted, kind=kind)
    require_right(repo, found)
    return found


def require_right(repo: ProjectRepository, going: Sequence[AnnotationHead]) -> None:
    """Refuse a deletion on several images to whoever may not review, before anything goes."""
    drawn = any(not a.is_prediction for a in going)
    rejecting.require_right(
        repo,
        [a.image_id for a in going],
        otherwise="Do it image by image",
        what="delete the annotations" if drawn else "reject the suggestions",
    )


def _delete(repo: ProjectRepository, wanted: AnnotationScope, kind: Kind) -> tuple[int, Summary]:
    """The images are held, and on record for an agent; the suggestions among what goes are turned down."""
    with changing(repo, partial(repo.annotations.matching, kind=kind), wanted) as (there, going):
        require_right(repo, going)
        summary = summed_up(repo, going)
        with dropping_emptied(repo, there.image_ids or ()):
            deleted = repo.annotations.delete_many([a.annotation_id for a in going])
        repo.predictions.record_decisions([a for a in going if a.is_prediction], accepted=False)
        log_edit(repo, going)
    return deleted, summary


def relabel_many(
    repo: ProjectRepository,
    label: str,
    wanted: AnnotationScope,
    *,
    kind: Kind = "all",
    dry_run: bool = False,
) -> Relabelled:
    """Give every matching annotation and/or prediction the class ``label``."""
    label = named(label, repo.classes.names())

    def find(scope: AnnotationScope) -> list[AnnotationHead]:
        return [a for a in repo.annotations.matching(scope, kind=kind) if a.label != label]

    if dry_run:
        found = find(wanted)
        check_relabel(repo, label, found)
        summary = summed_up(repo, found)
        return {
            "dry_run": True,
            "would_relabel": len(found),
            "to": label,
            "by_class": summary.by_class,
            "images": summary.images,
        }
    with changing(repo, find, wanted) as (_, matching):
        check_relabel(repo, label, matching)
        summary = summed_up(repo, matching)
        changed = repo.annotations.relabel(
            [a.annotation_id for a in matching], label, attributes=_values_as(repo, label, matching)
        )
        log_edit(repo, matching)
    events.emit("annotations.relabelled", project_id=repo.project_id, count=changed, to=label)
    return {"relabelled": changed, "to": label, "by_class": summary.by_class, "images": summary.images}


def _values_as(
    repo: ProjectRepository, label: str, matching: Sequence[AnnotationHead]
) -> dict[int, str | None]:
    """The values of objects that fit the class ``label``, by the object's id."""
    schemas = repo.classes.schemas_by_task()
    fitting: dict[int, str | None] = {}
    for annotation in matching:
        task_id = annotation.task_id if annotation.task_id is not None else repo.tasks.current().task_id
        schema = schemas.get(task_id, {}).get(label)
        attributes = schema.attributes if schema is not None else ()
        values = reconcile_values(attributes, load_values(annotation.attributes))
        fitting[annotation.annotation_id] = dump_values(values)
    return fitting
