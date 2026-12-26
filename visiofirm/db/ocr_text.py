"""The transcriptions of a project's text regions: searched, and put in reading order."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.filters.comparisons import like_literal
from visiofirm.db.records import TextRow
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation, image
from visiofirm.errors import NotFound

_ROW = (
    image.c.path,
    image.c.id,
    annotation.c.id,
    annotation.c.text,
    annotation.c.label,
    annotation.c.reading_order,
    annotation.c.confidence,
    annotation.c.origin,
    annotation.c.task_id,
)


class OcrText:
    """What annotations and predictions of active tasks, or of the bound one, transcribe."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def _containing(self, query: str) -> tuple[ColumnElement[bool], ...]:
        needle = f"%{like_literal(query)}%"
        return (
            image.c.project_id == self._scope.project_id,
            self._scope.in_scope(annotation),
            annotation.c.text.is_not(None),
            func.lower(annotation.c.text).like(needle.lower(), escape="\\"),
        )

    def search(self, query: str, *, limit: int = 200) -> list[TextRow]:
        """The first ``limit`` annotations and predictions whose transcription contains ``query``."""
        statement = (
            select(*_ROW)
            .join(image, image.c.id == annotation.c.image_id)
            .where(*self._containing(query))
            .order_by(image.c.id, annotation.c.id)
            .limit(limit)
        )
        with connection() as conn:
            return [TextRow(*row) for row in conn.execute(statement)]

    def count(self, query: str) -> int:
        """How many annotations and predictions contain ``query``, whatever :meth:`search` is limited to."""
        statement = (
            select(func.count(annotation.c.id))
            .join(image, image.c.id == annotation.c.image_id)
            .where(*self._containing(query))
        )
        with connection() as conn:
            return conn.execute(statement).scalar_one()

    def set_order(self, image_id: int, annotation_ids: Sequence[int]) -> int:
        """Number ``annotation_ids`` 1..n on one image; returns how many rows changed."""
        here = (annotation.c.image_id == image_id, self._scope.in_scope(annotation))
        changed = 0
        with atomic(), transaction() as conn:
            if not self._scope.hold_images(conn, [image_id]):
                raise NotFound("Image not found in project", image_id=image_id)
            for position, annotation_id in enumerate(annotation_ids, start=1):
                changed += conn.execute(
                    update(annotation)
                    .where(annotation.c.id == annotation_id, *here)
                    .values(reading_order=position, updated_at=_now())
                ).rowcount
            if changed:
                self._scope.touch(conn, [image_id])
        return changed
