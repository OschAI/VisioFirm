"""The annotations of a project: the final one of each image, and what models propose on it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from itertools import chain

from sqlalchemy import Connection, bindparam, delete, insert, select, update

from visiofirm.db.annotation_rows import Stored, content_of, filed, geometry_columns, stored_as_written
from visiofirm.db.annotation_scope import (
    AnnotationScope,
    Conditions,
    Kind,
    changing,
    heads,
    matching,
    saving,
)
from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.images import Images
from visiofirm.db.runs import keep_predictions as keep_of_run
from visiofirm.db.runs import require_runs, restore_predictions
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation, image
from visiofirm.domain import Annotation, AnnotationHead
from visiofirm.errors import NotFound

_EVERYTHING = AnnotationScope()


class Annotations:
    """Annotations and predictions: they share one table, where only a prediction has a confidence.

    A write refreshes what its images show, and marks them as just changed.
    """

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    # ------------------------------------------------------------------ read
    def of_image(self, image_id: int, *, predictions: bool | None = None) -> list[Annotation]:
        """Annotations for an image.

        ``predictions=None`` returns both, ``True`` only model proposals,
        ``False`` only human work.
        """
        chosen = [annotation.c.image_id == image_id, self._scope.owned(), self._scope.in_scope(annotation)]
        statement = select(annotation).where(*chosen, *_proposed(predictions)).order_by(annotation.c.id)
        with connection() as conn:
            return [Annotation.from_row(row._asdict()) for row in conn.execute(statement)]

    def by_image(
        self, image_ids: Sequence[int] | None = None, *, predictions: bool | None = False
    ) -> dict[int, list[Annotation]]:
        """Annotations for many images at once, keyed by image id.

        Exporters walk every image in a project; asking per image turned a
        10 000-image export into 10 000 round trips.
        """
        chosen = [self._scope.in_scope(annotation)]
        if image_ids is not None:
            chosen.append(among(annotation.c.image_id, image_ids))
        statement = select(annotation).where(*chosen, *_proposed(predictions))
        grouped: dict[int, list[Annotation]] = {}
        with connection() as conn:
            for row in conn.execute(statement.order_by(annotation.c.image_id, annotation.c.id)):
                grouped.setdefault(row.image_id, []).append(Annotation.from_row(row._asdict()))
        return grouped

    def get(self, annotation_id: int) -> Annotation:
        chosen = (annotation.c.id == annotation_id, self._scope.owned())
        with connection() as conn:
            row = conn.execute(select(annotation).where(*chosen)).first()
        task = self._scope.bound_task
        if row is None or (task is not None and row.task_id != task.task_id):
            raise NotFound("Annotation not found", annotation_id=annotation_id)
        return Annotation.from_row(row._asdict())

    def matching(self, wanted: AnnotationScope = _EVERYTHING, *, kind: Kind = "all") -> list[AnnotationHead]:
        """Annotations, predictions or both, narrowed by any of the filters.

        ``kind`` is ``predictions`` (model proposals), ``annotations`` (accepted
        ones) or ``all``.
        """
        return heads(matching(self._scope, wanted, kind))

    # -------------------------------------------------------- an image as a whole
    def replace(
        self,
        image_id: int,
        annotations: Sequence[Annotation],
        *,
        user_id: int | None,
        mark_reviewed: bool = True,
        keep_predictions: bool = False,
        origin: str | None = None,
        run_id: str | None = None,
        held: Collection[int] | None = None,
    ) -> int:
        """Replace everything on an image with what the annotator just drew; ``held`` is for :func:`saving`.

        Clearing predictions as well is deliberate: accepting a frame means the
        proposals have been adjudicated. With ``keep_predictions`` -- a draft
        saved while the annotator is still working -- items that carry a
        confidence are written back as proposals instead, so saving one edited
        box does not accept every other proposal on the image.
        """
        return self.replace_each(
            {image_id: annotations},
            user_id=user_id,
            mark_reviewed=mark_reviewed,
            keep_predictions=keep_predictions,
            origin=origin,
            run_id=run_id,
            held=held,
        )[image_id]

    def replace_each(
        self,
        found: Mapping[int, Sequence[Annotation]],
        *,
        user_id: int | None,
        mark_reviewed: bool = True,
        keep_predictions: bool = False,
        origin: str | None = None,
        run_id: str | None = None,
        held: Collection[int] | None = None,
    ) -> dict[int, int]:
        """:meth:`replace` for many images at once, in a few statements; how many each has."""
        # Deduplicate by content, but keep each survivor's own provenance.
        origins: dict[tuple[int, Annotation], tuple[str | None, str | None]] = {}
        images = [image_id for image_id, annotations in found.items() for _ in annotations]
        with saving(self._scope, found, held=held) as conn:
            stored = filed(conn, self._scope, chain.from_iterable(found.values()))
            for image_id, a in zip(images, stored, strict=True):
                origins.setdefault((image_id, content_of(a)), (a.origin, a.run_id))
            require_runs(conn, self._scope, {run_id, *(of_run for _, of_run in origins.values())})
            there = (among(annotation.c.image_id, found), self._scope.in_scope(annotation))
            conn.execute(delete(annotation).where(*there))
            rows = [
                {
                    **stored_as_written(a, run_id if of_run is None else of_run),
                    "image_id": image_id,
                    "user_id": None if proposal else user_id,
                    "confidence": a.confidence if proposal else None,
                    "origin": (source or "model") if proposal else (origin or "human"),
                }
                for (image_id, a), (source, of_run) in origins.items()
                for proposal in [keep_predictions and a.confidence is not None]
            ]
            if rows:
                conn.execute(insert(annotation), rows)
            if keep_predictions and run_id is not None:
                # An import's own predictions, beside the person's work it brings.
                own = [
                    on
                    for on, (_, of_run) in origins.items()
                    if on[1].confidence is not None and of_run is None
                ]
                keep_of_run(conn, ({**stored_as_written(a, run_id), "image_id": i} for i, a in own))
            if mark_reviewed:
                now = {"reviewed_at": _now(), "reviewed_by": user_id}
                conn.execute(update(image).where(among(image.c.id, found)).values(**now))
        counts = Counter(image_id for image_id, _ in origins)
        return {image_id: counts[image_id] for image_id in found}

    def replace_final(
        self, found: Mapping[int, Sequence[Annotation]], *, origin: str, user_id: int | None
    ) -> None:
        """Put these on images in place of what people drew there; their predictions stay."""
        said = {"user_id": user_id, "origin": origin}
        rows = [
            {**stored_as_written(item, None), **said, "image_id": image_id}
            for image_id, items in found.items()
            for item in items
        ]
        drawn = (among(annotation.c.image_id, found), annotation.c.confidence.is_(None))
        with transaction() as conn:
            conn.execute(delete(annotation).where(*drawn, self._scope.in_scope(annotation)))
            if rows:
                conn.execute(insert(annotation), rows)

    def rows(self, image_id: int) -> list[dict[str, object]]:
        """Every annotation row of an image, as plain values: what :meth:`restore` puts back."""
        return self.rows_by_image([image_id]).get(image_id, [])

    def rows_by_image(self, image_ids: Collection[int]) -> dict[int, list[dict[str, object]]]:
        """The same for each of these images that has any."""
        chosen = (among(annotation.c.image_id, image_ids), self._scope.owned())
        grouped: dict[int, list[dict[str, object]]] = {}
        with connection() as conn:
            for row in conn.execute(select(annotation).where(*chosen).order_by(annotation.c.id)):
                values = {
                    k: v.isoformat() if isinstance(v, datetime) else v
                    for k, v in row._asdict().items()
                    if k != "image_id"
                }
                grouped.setdefault(row.image_id, []).append(values)
        return grouped

    def restore(self, image_id: int, rows: Sequence[Mapping[str, object]]) -> int:
        """Put an image back to exactly these :meth:`rows` of an earlier moment."""
        Images(self._scope).get(image_id)
        columns = {c.name for c in annotation.columns} - {"id", "image_id", "created_at", "updated_at"}
        with saving(self._scope, [image_id]) as conn:
            restore_predictions(conn, self._scope, image_id, rows)
            conn.execute(delete(annotation).where(annotation.c.image_id == image_id))
            if rows:
                conn.execute(
                    insert(annotation),
                    [{"image_id": image_id, **{k: r.get(k) for k in columns}} for r in rows],
                )
        return len(rows)

    # ------------------------------------------------------------------ one of them
    def update(self, annotation_id: int, updated: Annotation, *, user_id: int | None) -> Annotation:
        """Replace one annotation's label and geometry in place, keeping its id."""
        current = self.get(annotation_id)
        with saving(self._scope, [current.image_id]) as conn:
            (updated,) = filed(
                conn, self._scope, [replace(updated, task_id=updated.task_id or current.task_id)]
            )
            values: dict[str, Stored | datetime] = {
                "label": updated.label,
                "kind": str(updated.kind),
                **geometry_columns(updated),
                "updated_at": _now(),
            }
            if updated.confidence is not None or current.confidence is not None:
                values["confidence"] = updated.confidence
            if not current.is_prediction:
                values["user_id"] = user_id
            if updated.origin:
                values["origin"] = updated.origin
            conn.execute(update(annotation).where(annotation.c.id == annotation_id).values(**values))
        return self.get(annotation_id)

    def delete(self, annotation_id: int) -> Annotation:
        """Delete one annotation; what it was."""
        current = self.get(annotation_id)
        with saving(self._scope, [current.image_id]) as conn:
            conn.execute(delete(annotation).where(annotation.c.id == annotation_id))
        return current

    # --------------------------------------------------------------- many by their ids
    def _with_ids(self, annotation_ids: Sequence[int]) -> Conditions:
        chosen = [among(annotation.c.id, annotation_ids), self._scope.owned()]
        if self._scope.bound_task is not None:
            chosen.append(self._scope.in_scope(annotation))
        return chosen

    def delete_many(self, annotation_ids: Sequence[int]) -> int:
        if not annotation_ids:
            return 0
        with changing(self._scope, self._with_ids(annotation_ids)) as (conn, chosen):
            return conn.execute(delete(annotation).where(*chosen)).rowcount

    def relabel(
        self,
        annotation_ids: Sequence[int],
        label: str,
        *,
        attributes: Mapping[int, str | None] | None = None,
    ) -> int:
        """Give annotations another class, and by id the attributes they have in it."""
        if not annotation_ids:
            return 0
        with changing(self._scope, self._with_ids(annotation_ids)) as (conn, chosen):
            renamed = update(annotation).where(*chosen).values(label=label, updated_at=_now())
            count = conn.execute(renamed).rowcount
            self._write_values(conn, chosen, attributes or {})
            return count

    def set_attributes(self, updates: Sequence[tuple[int, str | None]]) -> int:
        """Set or clear stored attribute JSON on annotation rows."""
        if not updates:
            return 0
        values = dict(updates)
        with changing(self._scope, self._with_ids([*values])) as (conn, chosen):
            return self._write_values(conn, chosen, values)

    def _write_values(self, conn: Connection, chosen: Conditions, values: Mapping[int, str | None]) -> int:
        """Store the attributes of those of these rows that are ``chosen``; how many."""
        there = conn.execute(select(annotation.c.id).where(*chosen)).scalars()
        rows = [{"of_id": i, "of_values": values[i], "now": _now()} for i in there if i in values]
        if rows:
            one = update(annotation).where(annotation.c.id == bindparam("of_id"))
            stored = one.values(attributes=bindparam("of_values"), updated_at=bindparam("now"))
            conn.execute(stored, rows)
        return len(rows)


def _proposed(predictions: bool | None) -> Conditions:
    """Only model proposals, only human work, or both."""
    if predictions is None:
        return []
    confidence = annotation.c.confidence
    return [confidence.is_not(None) if predictions else confidence.is_(None)]
