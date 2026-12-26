"""Each person's own pass over an image, beside its final set (``annotation``)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from sqlalchemy import Connection, and_, delete, func, insert, literal, null, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Select

from visiofirm.core.days import Period
from visiofirm.db.annotation_rows import content_of, filed, geometry_columns
from visiofirm.db.engine import among, atomic, connection, transaction
from visiofirm.db.images import Images
from visiofirm.db.records import AnnotationSetRecord, SetStatus
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation_set, image, item_response, set_annotation, users
from visiofirm.domain import Annotation
from visiofirm.errors import AlreadyStored, Conflict, NotFound


@dataclass(frozen=True, slots=True)
class Pass:
    """A set that somebody submitted, and whether that was in the period asked about."""

    set_id: int
    image_id: int
    owner_id: int
    in_period: bool


class AnnotationSets:
    """One set per person and image at most, a draft until they submit it."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    # ------------------------------------------------------------------ read
    def _sets(self) -> Select[tuple[object, ...]]:
        objects = (
            select(func.count(set_annotation.c.id))
            .where(set_annotation.c.set_id == annotation_set.c.id)
            .scalar_subquery()
        )
        return (
            select(
                annotation_set,
                func.trim(users.c.first_name + literal(" ") + users.c.last_name).label("owner_name"),
                objects.label("objects"),
            )
            .join(image, image.c.id == annotation_set.c.image_id)
            .join(users, users.c.id == annotation_set.c.owner_id)
            .where(image.c.project_id == self._scope.project_id)
        )

    def of_image(self, image_id: int) -> list[AnnotationSetRecord]:
        """Every person's set on an image, oldest first."""
        statement = self._sets().where(annotation_set.c.image_id == image_id).order_by(annotation_set.c.id)
        with connection() as conn:
            return [_record(row) for row in conn.execute(statement).mappings()]

    def get(self, set_id: int) -> AnnotationSetRecord:
        with connection() as conn:
            row = conn.execute(self._sets().where(annotation_set.c.id == set_id)).mappings().first()
        if row is None:
            raise NotFound("Annotation set not found", set_id=set_id)
        return _record(row)

    def _objects(self) -> Select[tuple[object, ...]]:
        """``set_annotation`` rows shaped like ``annotation`` rows, for ``Annotation.from_row``."""
        return (
            select(
                set_annotation,
                annotation_set.c.image_id,
                annotation_set.c.owner_id.label("user_id"),
                null().label("confidence"),
            )
            .join(annotation_set, annotation_set.c.id == set_annotation.c.set_id)
            .join(image, image.c.id == annotation_set.c.image_id)
            .where(image.c.project_id == self._scope.project_id, self._scope.in_scope(set_annotation))
        )

    def objects(self, set_id: int) -> list[Annotation]:
        """What one person drew."""
        statement = self._objects().where(set_annotation.c.set_id == set_id).order_by(set_annotation.c.id)
        with connection() as conn:
            return [Annotation.from_row(row._asdict()) for row in conn.execute(statement)]

    def objects_of_image(self, image_id: int) -> dict[int, list[Annotation]]:
        """Every set's objects on an image, keyed by set id."""
        return self.objects_of_images([image_id]).get(image_id, {})

    def objects_of_images(self, image_ids: Collection[int]) -> dict[int, dict[int, list[Annotation]]]:
        """The same for each of these images that has any."""
        return self._by_image_and_set(among(annotation_set.c.image_id, image_ids))

    def submitted_objects(self, image_ids: Collection[int]) -> dict[int, dict[int, list[Annotation]]]:
        """The objects of every submitted set of these images, by image and then set."""
        return self._by_image_and_set(
            among(annotation_set.c.image_id, image_ids), annotation_set.c.status == "submitted"
        )

    def passes_beside(self, period: Period) -> list[Pass]:
        """Every submitted set of the images on which one was submitted in a period."""
        moment = func.coalesce(annotation_set.c.submitted_at, annotation_set.c.updated_at)
        within = and_(moment >= period.start, moment < period.end)
        submitted = (image.c.project_id == self._scope.project_id, annotation_set.c.status == "submitted")
        there = select(annotation_set.c.image_id).join(image).where(*submitted, within)
        passes = select(annotation_set.c.id, annotation_set.c.image_id, annotation_set.c.owner_id, within)
        chosen = (annotation_set.c.status == "submitted", annotation_set.c.image_id.in_(there))
        with connection() as conn:
            rows = conn.execute(passes.where(*chosen).order_by(annotation_set.c.id))
            return [Pass(set_id, image_id, owner, bool(now)) for set_id, image_id, owner, now in rows]

    def _by_image_and_set(self, *chosen: ColumnElement[bool]) -> dict[int, dict[int, list[Annotation]]]:
        statement = self._objects().add_columns(set_annotation.c.set_id.label("of_set"))
        grouped: dict[int, dict[int, list[Annotation]]] = {}
        with connection() as conn:
            for row in conn.execute(statement.where(*chosen).order_by(set_annotation.c.id)):
                of_image = grouped.setdefault(row.image_id, {})
                of_image.setdefault(row.of_set, []).append(Annotation.from_row(row._asdict()))
        return grouped

    def images_with_any(self, image_ids: Collection[int]) -> set[int]:
        """Those of these images that somebody has a set of."""
        statement = select(annotation_set.c.image_id).where(among(annotation_set.c.image_id, image_ids))
        with connection() as conn:
            return set(conn.execute(statement.distinct()).scalars())

    def submitted_by(self, owner_id: int, image_ids: Collection[int]) -> set[int]:
        """Those of these images of which this person submitted a set."""
        if not image_ids:
            return set()
        theirs = (annotation_set.c.owner_id == owner_id, annotation_set.c.status == "submitted")
        statement = select(annotation_set.c.image_id).where(*theirs)
        with connection() as conn:
            return set(conn.execute(statement.where(among(annotation_set.c.image_id, image_ids))).scalars())

    # ----------------------------------------------------------------- write
    def create(self, image_id: int, owner_id: int, annotations: Sequence[Annotation]) -> AnnotationSetRecord:
        """Start one person's set on an image, empty or from what they were handed."""
        begun = insert(annotation_set).values(image_id=image_id, owner_id=owner_id, status="draft")
        begun = begun.returning(annotation_set.c.id)
        try:
            with atomic(), transaction() as conn:
                self._scope.hold_images(conn, [image_id])
                Images(self._scope).get(image_id)  # it may be gone by now
                set_id = conn.execute(begun).scalar_one()
                self._add_objects(conn, set_id, annotations)
        except AlreadyStored:
            raise Conflict("You already have an annotation of this image", image_id=image_id) from None
        return self.get(set_id)

    def _add_objects(self, conn: Connection, set_id: int, annotations: Sequence[Annotation]) -> None:
        # A set holds what a person stands behind: a prediction they kept loses
        # its confidence and keeps its provenance.
        origins: dict[Annotation, str | None] = {}
        for a in filed(conn, self._scope, annotations):
            origins.setdefault(replace(content_of(a), confidence=None), a.origin)
        rows = [
            {
                "set_id": set_id,
                "kind": str(a.kind),
                "label": a.label,
                "origin": origin or "human",
                **{k: v for k, v in geometry_columns(a).items() if k not in ("track_id", "run_id")},
            }
            for a, origin in origins.items()
        ]
        if rows:
            conn.execute(insert(set_annotation), rows)

    def replace(
        self, set_id: int, annotations: Sequence[Annotation], *, status: SetStatus
    ) -> AnnotationSetRecord:
        """Replace a set's objects and set its status in one step."""
        record = self.get(set_id)
        now = _now()
        submitted = record.submitted_at if record.status == "submitted" else None
        values = {
            "status": status,
            "updated_at": now,
            "submitted_at": (submitted or now) if status == "submitted" else None,
        }
        mine = (set_annotation.c.set_id == set_id, self._scope.in_scope(set_annotation))
        with atomic(), transaction() as conn:
            self._scope.hold_images(conn, [record.image_id])
            conn.execute(delete(set_annotation).where(*mine))
            self._add_objects(conn, set_id, annotations)
            conn.execute(update(annotation_set).where(annotation_set.c.id == set_id).values(**values))
            self._scope.refresh_columns(conn, [record.image_id])
        return self.get(set_id)

    def reopen(self, image_id: int) -> None:
        """Submitted sets back to drafts: a rejected image is reworked by the people who made it."""
        submitted = (annotation_set.c.image_id == image_id, annotation_set.c.status == "submitted")
        with transaction() as conn:
            conn.execute(update(annotation_set).where(*submitted).values(status="draft", submitted_at=None))

    def delete(self, set_id: int) -> None:
        """Remove a person's set, and what they answered in it."""
        record = self.get(set_id)
        answers = (item_response.c.image_id == record.image_id, item_response.c.set_id == set_id)
        with atomic(), transaction() as conn:
            self._scope.hold_images(conn, [record.image_id])
            conn.execute(delete(annotation_set).where(annotation_set.c.id == set_id))
            conn.execute(delete(item_response).where(*answers))
            self._scope.refresh_columns(conn, [record.image_id])


def _record(row: RowMapping) -> AnnotationSetRecord:
    return AnnotationSetRecord(
        set_id=row["id"],
        image_id=row["image_id"],
        owner_id=row["owner_id"],
        owner_name=row["owner_name"],
        status=row["status"],
        objects=row["objects"],
        updated_at=row["updated_at"],
        submitted_at=row["submitted_at"],
    )
