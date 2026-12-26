"""What the image browser shows of each image beside its own row, for one page of them.

A few grouped queries, bounded by the page and never by the project: a page is at most a few
hundred ids, and each is read through an index on the image.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from sqlalchemy import Connection, and_, func, select

from visiofirm.db.engine import among
from visiofirm.db.filters.objects import MEAN_UNCERTAINTY
from visiofirm.db.records import ImageRow, SetOwner
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, annotation_flag, annotation_set, image_comment
from visiofirm.db.workflow import assignees, claims

NO_DETAILS = ImageRow(
    image_id=0, path="", width=0, height=0, annotated=False, predicted=False, reviewed=False, reviewer_id=None
)
Details = dict[int, ImageRow]


def image_details(conn: Connection, scope: ProjectScope, ids: Sequence[int]) -> Details:
    """By image id; an image that nothing is known of is left out."""
    if not ids:
        return {}
    details = _objects(conn, scope, ids)
    for add in _FURTHER:
        add(conn, scope, ids, details)
    return details


def _of(details: Details, image_id: int) -> ImageRow:
    return details.get(image_id, NO_DETAILS)


def _objects(conn: Connection, scope: ProjectScope, ids: Sequence[int]) -> Details:
    """The annotations and predictions in scope, counted, with their classes."""
    human = annotation.c.confidence.is_(None)
    machine = annotation.c.confidence.is_not(None)
    by_model = and_(annotation.c.origin.is_not(None), annotation.c.origin.not_in(("human", "import")))
    totals = (
        conn.execute(
            select(
                annotation.c.image_id,
                func.count(annotation.c.id).filter(human).label("objects"),
                func.count(annotation.c.id).filter(machine).label("predictions"),
                func.max(annotation.c.confidence).filter(machine).label("max_confidence"),
                func.min(annotation.c.confidence).filter(machine).label("min_confidence"),
                MEAN_UNCERTAINTY.label("uncertainty"),
                func.min(annotation.c.origin).filter(by_model).label("pre_annotator"),
                func.max(func.coalesce(annotation.c.updated_at, annotation.c.created_at)).label("updated_at"),
            )
            .where(among(annotation.c.image_id, ids), scope.in_scope(annotation))
            .group_by(annotation.c.image_id)
        )
        .mappings()
        .all()
    )
    classes: dict[int, list[str]] = {}
    for image_id, label in conn.execute(
        select(annotation.c.image_id, annotation.c.label)
        .where(among(annotation.c.image_id, ids), scope.in_scope(annotation))
        .distinct()
        .order_by(annotation.c.image_id, annotation.c.label)
    ):
        classes.setdefault(image_id, []).append(label)
    return {
        t["image_id"]: replace(
            NO_DETAILS,
            annotated=t["objects"] > 0,
            predicted=t["predictions"] > 0,
            objects=t["objects"],
            predictions=t["predictions"],
            max_confidence=_opt_float(t["max_confidence"]),
            min_confidence=_opt_float(t["min_confidence"]),
            uncertainty=_opt_float(t["uncertainty"]),
            pre_annotator=t["pre_annotator"],
            classes=tuple(classes.get(t["image_id"], ())),
            updated_at=t["updated_at"],
        )
        for t in totals
    }


def _opt_float(value: float | None) -> float | None:
    return None if value is None else float(value)  # PostgreSQL averages to a Decimal


def _add_flags(conn: Connection, scope: ProjectScope, ids: Sequence[int], details: Details) -> None:
    for image_id, count in conn.execute(
        select(annotation_flag.c.image_id, func.count())
        .where(among(annotation_flag.c.image_id, ids), annotation_flag.c.resolved_at.is_(None))
        .group_by(annotation_flag.c.image_id)
    ):
        details[image_id] = replace(_of(details, image_id), open_flags=count)


def _add_comments(conn: Connection, scope: ProjectScope, ids: Sequence[int], details: Details) -> None:
    issue = image_comment.c.kind == "issue"
    for image_id, threads, issues in conn.execute(
        select(image_comment.c.image_id, func.count(), func.count().filter(issue))
        .where(
            among(image_comment.c.image_id, ids),
            image_comment.c.parent_id.is_(None),
            image_comment.c.resolved_at.is_(None),
        )
        .group_by(image_comment.c.image_id)
    ):
        details[image_id] = replace(_of(details, image_id), open_comments=threads, open_issue_threads=issues)


def _add_text(conn: Connection, scope: ProjectScope, ids: Sequence[int], details: Details) -> None:
    """OCR: each image's transcriptions in reading order, joined by newlines."""
    texts: dict[int, list[str]] = {}
    for image_id, transcribed in conn.execute(
        select(annotation.c.image_id, annotation.c.text)
        .where(
            among(annotation.c.image_id, ids),
            annotation.c.text.is_not(None),
            scope.in_scope(annotation),
        )
        .order_by(
            annotation.c.image_id,
            func.coalesce(annotation.c.reading_order, 2147483647),
            annotation.c.confidence.is_not(None),
            annotation.c.id,
        )
    ):
        if transcribed:
            texts.setdefault(image_id, []).append(str(transcribed))
    for image_id, found in texts.items():
        details[image_id] = replace(_of(details, image_id), text="\n".join(found))


def _add_people(conn: Connection, scope: ProjectScope, ids: Sequence[int], details: Details) -> None:
    """Who annotated each on their own, who is to, and who has it open."""
    owners: dict[int, list[SetOwner]] = {}
    for image_id, owner_id, status in conn.execute(
        select(annotation_set.c.image_id, annotation_set.c.owner_id, annotation_set.c.status)
        .where(among(annotation_set.c.image_id, ids))
        .order_by(annotation_set.c.image_id, annotation_set.c.id)
    ):
        owners.setdefault(image_id, []).append(SetOwner(owner_id, status))
    for image_id, found in owners.items():
        details[image_id] = replace(_of(details, image_id), annotators=tuple(found))
    for image_id, held in assignees(conn, scope.project_id, ids).items():
        details[image_id] = replace(_of(details, image_id), assignees=tuple(held))
    for image_id, held in claims(conn, ids).items():
        details[image_id] = replace(_of(details, image_id), claims=tuple(held))


_Add = Callable[[Connection, ProjectScope, Sequence[int], Details], None]
_FURTHER: tuple[_Add, ...] = (_add_flags, _add_comments, _add_text, _add_people)
