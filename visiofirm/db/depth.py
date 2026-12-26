"""What is stored of the depth maps estimated for a project's images."""

from __future__ import annotations

from dataclasses import asdict

from sqlalchemy import delete, insert, select
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.images import Images, image_record
from visiofirm.db.records import DepthRecord
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import depth_map, image
from visiofirm.domain import ImageRecord


class DepthMaps:
    """One depth map per image at most."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def get(self, image_id: int) -> DepthRecord | None:
        with connection() as conn:
            row = conn.execute(select(depth_map).where(depth_map.c.image_id == image_id)).mappings().first()
        return _record(row) if row else None

    def save(self, record: DepthRecord) -> None:
        """Record an estimate, replacing any earlier one of the image."""
        with self._scope.holding([record.image_id]), transaction() as conn:
            Images(self._scope).get(record.image_id)  # it may have been deleted during the estimate
            conn.execute(delete(depth_map).where(depth_map.c.image_id == record.image_id))
            conn.execute(insert(depth_map).values(**asdict(record)))

    def missing(self) -> list[ImageRecord]:
        """The images without an estimate, in the order of their ids."""
        estimated = select(depth_map.c.image_id)
        statement = self._scope.images().where(image.c.id.not_in(estimated)).order_by(image.c.id)
        with connection() as conn:
            return [image_record(row) for row in conn.execute(statement).mappings()]


def _record(row: RowMapping) -> DepthRecord:
    return DepthRecord(
        image_id=row["image_id"],
        path=row["path"],
        model=row["model"],
        min_depth=row["min_depth"],
        max_depth=row["max_depth"],
        width=row["width"],
        height=row["height"],
        fx=row["fx"],
        fy=row["fy"],
        cx=row["cx"],
        cy=row["cy"],
    )
