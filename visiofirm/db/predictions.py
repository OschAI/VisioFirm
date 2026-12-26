"""What models propose on a project's images, until a person accepts it or turns it down."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from sqlalchemy import Connection, delete, insert, update

from visiofirm.core.actor import current as current_actor
from visiofirm.db.annotation_rows import filed, stored_as_written
from visiofirm.db.annotation_scope import (
    AnnotationScope,
    changing,
    heads,
    images_of,
    proposals,
    saving,
)
from visiofirm.db.engine import atomic, connection, transaction
from visiofirm.db.runs import RunCounts, forget_predictions, record_writes, require_runs
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation, prediction_decision, run_prediction
from visiofirm.domain import Annotation, AnnotationHead

_EVERYTHING = AnnotationScope()


class Predictions:
    """The pending proposals. Each is a row of ``annotation`` with a confidence, and what wrote it is a run."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def put(
        self,
        proposed: Mapping[int, Sequence[Annotation]],
        *,
        origin: str | None = None,
        run_id: str | None = None,
        replace: bool = False,
    ) -> int:
        """Store model proposals by image, leaving human annotations untouched; returns how many.

        With ``replace`` the images' pending proposals go first, as if their runs had never written there.
        """
        images = [image_id for image_id, on_image in proposed.items() for _ in on_image]
        found = [a for on_image in proposed.values() for a in on_image]
        if not found and not replace:
            return 0
        with atomic():
            with saving(self._scope, proposed) as conn:
                rows = [
                    {
                        **stored_as_written(a, a.run_id or run_id),
                        "image_id": image_id,
                        "confidence": a.confidence or 0.0,
                        "origin": a.origin or origin or "model",
                    }
                    for image_id, a in zip(images, filed(conn, self._scope, found), strict=True)
                ]
                counts = self._withdraw(conn, proposed) if replace else RunCounts()
                if rows:
                    require_runs(conn, self._scope, {a.run_id or run_id for a in found})
                    record_writes(conn, rows, counts)
                    conn.execute(insert(annotation), rows)
            counts.store(conn, self._scope)
        return len(found)

    def matching(self, wanted: AnnotationScope = _EVERYTHING) -> list[AnnotationHead]:
        """The proposals an accept or discard with the same scope would touch."""
        return heads(proposals(self._scope, wanted))

    def images(self, wanted: AnnotationScope = _EVERYTHING) -> list[int]:
        """The images that have any of these proposals."""
        with connection() as conn:
            return images_of(conn, proposals(self._scope, wanted))

    def accept(self, wanted: AnnotationScope = _EVERYTHING, *, user_id: int | None) -> int:
        """Promote model proposals to human annotations ("blind trust").

        The proposal's ``origin`` is kept, so an accepted agent proposal still
        says it came from the agent; ``user_id`` records who accepted it.
        """
        with changing(self._scope, proposals(self._scope, wanted)) as (conn, chosen):
            accepted = {"confidence": None, "user_id": user_id, "updated_at": _now()}
            return conn.execute(update(annotation).where(*chosen).values(**accepted)).rowcount

    def discard(self, wanted: AnnotationScope = _EVERYTHING) -> int:
        """Delete pending proposals a person turned down. What their runs wrote stays on record."""
        with changing(self._scope, proposals(self._scope, wanted)) as (conn, chosen):
            return conn.execute(delete(annotation).where(*chosen)).rowcount

    def record_decisions(self, items: Sequence[Annotation | AnnotationHead], *, accepted: bool) -> None:
        """Keep what whoever acts said of these proposals: how good their model is."""
        if not items:
            return
        said = {
            "project_id": self._scope.project_id,
            "accepted": accepted,
            "user_id": current_actor().user_id,
        }
        with transaction() as conn:
            conn.execute(
                insert(prediction_decision),
                [
                    {
                        **said,
                        "origin": a.origin or "model",
                        "label": a.label,
                        "confidence": a.confidence,
                    }
                    for a in items
                ],
            )

    def _withdraw(self, conn: Connection, image_ids: Collection[int]) -> RunCounts:
        """Clear these images' pending proposals, as if their runs had never written there."""
        chosen = proposals(self._scope, AnnotationScope(image_ids=list(image_ids)))
        counts = forget_predictions(conn, chosen, self._scope.in_scope(run_prediction))
        conn.execute(delete(annotation).where(*chosen))
        return counts
