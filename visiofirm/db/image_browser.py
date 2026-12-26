"""The image browser's list: one page of it in any order, how many images it has, and where one of them is.

Built for projects of a hundred thousand images and more. A page finds its images by their ids first and
reads only those. A filter looks up each image in ``ix_annotation_image``, and stops at a full page; an order
by what the annotations say looks up every image there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Select

from visiofirm.db.engine import among, connection
from visiofirm.db.filters.conditions import conditions
from visiofirm.db.filters.objects import has_object
from visiofirm.db.filters.sorting import (
    SortSpec,
    after_cursor,
    cursor_typed,
    cursor_value,
    order_of,
    resolve_sort,
)
from visiofirm.db.image_details import NO_DETAILS, image_details
from visiofirm.db.images import Images
from visiofirm.db.records import (
    ImageCounts,
    ImageFilter,
    ImageOrder,
    ImageRow,
    ImageStatus,
)
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, image

_SHOWN = (
    image.c.id,
    image.c.path,
    image.c.width,
    image.c.height,
    image.c.updated_at,
    image.c.split,
    image.c.reviewed_at,
    image.c.reviewed_by,
    image.c.agreement,
    image.c.agreement_ai,
    image.c.stage,
)
EVERY = ImageFilter()


class ImageBrowser:
    """The images that a filter lets through, listed with what the browser's columns show."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def page(
        self,
        f: ImageFilter,
        *,
        order: ImageOrder | None = None,
        after: str | None = None,
        offset: int = 0,
        limit: int | None = 100,
    ) -> list[ImageRow]:
        """One page of images in ``order``.

        ``order`` is id, name, either reversed with a leading '-', a custom
        column (``col:<key>`` / ``-col:<key>``), or a sort over updated,
        confidence (min/max), agreement, uncertainty, objects, comments or
        similarity. Without one it is what ``order_of`` says.
        ``after`` is the last row of the previous page's cursor: the next page
        starts right after it, however deep. An ``offset`` is counted from
        there (or from the start).
        """
        with connection() as conn:
            spec = resolve_sort(conn, self._scope, order_of(f, order), f)
            images = spec.of(conditions(conn, self._scope, f))
            found = images.listed
            if after is not None:
                found = found.where(after_cursor(spec, images, after, self._listed_path))
            found = found.order_by(*_order(spec, images.value, images.image_id)).offset(offset).limit(limit)
            rows = conn.execute(_page(spec, found)).mappings().all()
            details = image_details(conn, self._scope, [r["id"] for r in rows])
        listed = [_row(r, details.get(r["id"], NO_DETAILS)) for r in rows]
        if spec.kind != "value":
            return listed
        return [
            replace(shown, sort_value=cursor_value(r["__sort"], spec.value_type))
            for shown, r in zip(listed, rows, strict=True)
        ]

    def _listed_path(self, filename: str) -> str:
        """The stored path behind a name in a listing, where a video's frames are named after its file."""
        if not self._scope.setup_type.is_video:
            return Images(self._scope).path(filename)
        return str((self._scope.root / "videos" / Path(filename).name).resolve())

    def rows(self, ids: Sequence[int]) -> list[ImageRow]:
        """The rows for these ids, in the order given."""
        if not ids:
            return []
        owned = image.c.project_id == self._scope.project_id
        with connection() as conn:
            rows = conn.execute(select(*_SHOWN).where(owned, among(image.c.id, ids))).mappings().all()
            details = image_details(conn, self._scope, [r["id"] for r in rows])
        found = {r["id"]: _row(r, details.get(r["id"], NO_DETAILS)) for r in rows}
        return [found[i] for i in ids if i in found]

    def ids(self, f: ImageFilter) -> list[int]:
        """Every matching id, in id order: for sampling, never for listing."""
        with connection() as conn:
            where = conditions(conn, self._scope, f)
            return list(conn.execute(select(image.c.id).where(*where).order_by(image.c.id)).scalars())

    def count(self, f: ImageFilter) -> int:
        with connection() as conn:
            where = conditions(conn, self._scope, f)
            return conn.execute(select(func.count()).select_from(image).where(*where)).scalar_one()

    def counts(self) -> ImageCounts:
        """How many images fall in each of the browser's buckets, in one pass."""
        # Joined image by image: PostgreSQL has not counted a project just imported, takes it for an empty one, and
        # would work out a sum of all its annotations again for each of its images.
        predictions = func.count(annotation.c.confidence)
        by_image = (
            select(
                image.c.reviewed_at,
                (func.count(annotation.c.image_id) - predictions).label("annotations"),
                predictions.label("predictions"),
            )
            .select_from(image.outerjoin(annotation, annotation.c.image_id == image.c.id))
            .where(image.c.project_id == self._scope.project_id)
            .group_by(image.c.id)
            .subquery()
        )
        done = or_(by_image.c.annotations > 0, by_image.c.reviewed_at.is_not(None))
        statement = select(
            func.count().label("total"),
            func.coalesce(func.sum(case((done, 1), else_=0)), 0).label("done"),
            func.coalesce(func.sum(case((done, 0), (by_image.c.predictions > 0, 1), else_=0)), 0).label(
                "pre_annotated"
            ),
        ).select_from(by_image)
        with connection() as conn:
            r = conn.execute(statement).mappings().one()
        return ImageCounts(
            r["total"], r["done"], r["pre_annotated"], r["total"] - r["done"] - r["pre_annotated"]
        )

    def statuses(self, f: ImageFilter = EVERY) -> list[ImageStatus]:
        """Annotated, predicted (in the bound task) and reviewed or not, per image, in id order."""
        confidence = annotation.c.confidence
        annotated = has_object(self._scope, confidence.is_(None)).label("annotated")
        predicted = has_object(self._scope, confidence.is_not(None)).label("predicted")
        shown = (image.c.id, image.c.path, annotated, predicted, image.c.reviewed_at, image.c.reviewed_by)
        with connection() as conn:
            where = conditions(conn, self._scope, f)
            rows = conn.execute(select(*shown).where(*where).order_by(image.c.id)).mappings().all()
        return [
            ImageStatus(
                image_id=r["id"],
                path=r["path"],
                annotated=r["annotated"],
                predicted=r["predicted"],
                reviewed=r["reviewed_at"] is not None,
                reviewer_id=r["reviewed_by"],
            )
            for r in rows
        ]

    def position(self, f: ImageFilter, order: ImageOrder | None, filename: str) -> int | None:
        """Where an image falls in the filtered, sorted list; ``None`` when it is not in it."""
        path = Images(self._scope).path(filename)
        with connection() as conn:
            spec = resolve_sort(conn, self._scope, order_of(f, order), f)
            where = conditions(conn, self._scope, f)
            target = conn.execute(
                select(image.c.id, image.c.path).where(*where, image.c.path == path)
            ).first()
            if target is None:
                return None

            def count(*further: ColumnElement[bool]) -> int:
                return conn.execute(
                    select(func.count()).select_from(image).where(*where, *further)
                ).scalar_one()

            if spec.kind == "id":
                return count(image.c.id > target.id if spec.descending else image.c.id < target.id)
            if spec.kind == "name":
                return count(image.c.path > target.path if spec.descending else image.c.path < target.path)
            images = spec.of(where)
            of_target = (
                select(spec.expression.label("value")).select_from(spec.source).where(image.c.id == target.id)
            )
            raw = conn.execute(of_target).mappings().one()["value"]
            value, expr = cursor_typed(cursor_value(raw, spec.value_type), spec.value_type), images.value
            before: ColumnElement[bool] = images.image_id < target.id
            if value is None:
                nearer = or_(expr.is_not(None), before)
            else:
                further = expr > value if spec.descending else expr < value
                nearer = and_(expr.is_not(None), or_(further, and_(expr == value, before)))
            listed = images.listed.where(nearer).subquery()
            return conn.execute(select(func.count()).select_from(listed)).scalar_one()


def _page(spec: SortSpec, found: Select[int, object]) -> Select[tuple[object, ...]]:
    """What a page lists of its images, with the value each is sorted by as ``__sort``.

    The images are found first, by their ids alone: indexes hold what most orders need, and
    an image before the page, or after it, is never read.
    """
    page = found.subquery("page")
    shown = select(*_SHOWN, page.c.value.label("__sort")).join_from(page, image, image.c.id == page.c.id)
    return shown.order_by(*_order(spec, page.c.value, page.c.id))


def _order(
    spec: SortSpec, value: ColumnElement[object], image_id: ColumnElement[object]
) -> list[ColumnElement[object]]:
    directed = value.desc() if spec.descending else value.asc()
    if spec.kind != "value":  # an id or a name is never missing or shared
        return [directed]
    return [directed.nulls_last(), image_id]


def _row(r: RowMapping, detail: ImageRow) -> ImageRow:
    return replace(
        detail,
        image_id=r["id"],
        path=r["path"],
        width=r["width"],
        height=r["height"],
        updated_at=_later(detail.updated_at, r["updated_at"]),
        reviewed=r["reviewed_at"] is not None,
        reviewer_id=r["reviewed_by"],
        agreement=r["agreement"],
        agreement_ai=r["agreement_ai"],
        stage=r["stage"],
        split=r["split"],
    )


def _later(first: datetime | None, second: datetime | None) -> datetime | None:
    """The later of two stored timestamps; either may be absent."""
    if first is None:
        return second
    if second is None:
        return first
    return max(first, second)
