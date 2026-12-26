"""Questions about the images of a project, for a person to answer."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation_flag
from visiofirm.errors import NotFound


def _flag(row: RowMapping) -> dict[str, JsonValue]:
    """Every column; its times as text."""
    return {name: value.isoformat() if isinstance(value, datetime) else value for name, value in row.items()}


class Flags:
    def __init__(self, scope: ProjectScope) -> None:
        self._project_id = scope.project_id
        self._ours = annotation_flag.c.project_id == scope.project_id

    def get(self, flag_id: int) -> dict[str, JsonValue]:
        with connection() as conn:
            row = (
                conn.execute(select(annotation_flag).where(annotation_flag.c.id == flag_id, self._ours))
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound("Flag not found", flag_id=flag_id)
        return _flag(row)

    def all(self, *, open_only: bool = True, image_id: int | None = None) -> list[dict[str, JsonValue]]:
        statement = select(annotation_flag).where(self._ours)
        if open_only:
            statement = statement.where(annotation_flag.c.resolved_at.is_(None))
        if image_id is not None:
            statement = statement.where(annotation_flag.c.image_id == image_id)
        with connection() as conn:
            rows = conn.execute(statement.order_by(annotation_flag.c.id)).mappings()
            return [_flag(row) for row in rows]

    def add(
        self, image_id: int, annotation_id: int | None, reason: str, *, origin: str, user_id: int | None
    ) -> int:
        """Its id."""
        raised = insert(annotation_flag).values(
            project_id=self._project_id,
            image_id=image_id,
            annotation_id=annotation_id,
            reason=reason,
            origin=origin,
            created_by=user_id,
        )
        with transaction() as conn:
            key = conn.execute(raised).inserted_primary_key
        assert key is not None  # which the insert of one row always has
        return int(key[0])

    def add_to_many(
        self, image_ids: Collection[int], reason: str, *, origin: str, user_id: int | None
    ) -> None:
        raised = {
            "project_id": self._project_id,
            "reason": reason,
            "origin": origin,
            "created_by": user_id,
            "created_at": _now(),
        }
        with transaction() as conn:
            conn.execute(insert(annotation_flag), [{**raised, "image_id": n} for n in image_ids])

    def resolve(self, flag_id: int, resolution: str, *, user_id: int | None) -> None:
        with transaction() as conn:
            conn.execute(
                update(annotation_flag)
                .where(annotation_flag.c.id == flag_id)
                .values(resolved_at=_now(), resolved_by=user_id, resolution=resolution)
            )
