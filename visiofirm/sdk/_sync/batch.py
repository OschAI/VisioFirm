# Written by tools/sync_sdk.py from visiofirm/sdk/_async/batch.py: edit that file, then run the script again.
"""Many images' annotations in few requests: ``project.batch()``."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from types import TracebackType
from typing import TYPE_CHECKING

from visiofirm.errors import ValidationFailed
from visiofirm.schemas.batch import MAX_BATCH_IMAGES, BatchSaved
from visiofirm.sdk.models import AnnotationInput

if TYPE_CHECKING:
    from visiofirm.sdk._sync.projects.project import Project


class Batch(AbstractContextManager["Batch"]):
    """Annotation writes buffered and sent ``size`` images per request; see :meth:`Project.batch`.

    Each image's annotations (or suggestions) are replaced by everything the
    batch was given for it, so give an image's items before the request that
    carries it leaves: adding to an image already sent is refused rather than
    replacing what was sent. Leaving the ``with`` block sends the rest; an
    exception in it sends nothing more.
    """

    def __init__(self, project: Project, *, size: int, mark_reviewed: bool, origin: str | None) -> None:
        if not 0 < size <= MAX_BATCH_IMAGES:
            raise ValueError(f"A batch request holds 1 to {MAX_BATCH_IMAGES} images, not {size}")
        self.project = project
        self.size = size
        self.mark_reviewed = mark_reviewed
        self.origin = origin
        self.saved = BatchSaved(images=0, annotations=0, predictions=0)
        self._annotations: dict[str, list[AnnotationInput]] = {}
        self._predictions: dict[str, list[AnnotationInput]] = {}
        self._sent: dict[str, set[str]] = {"annotations": set(), "predictions": set()}

    def annotate(self, image: str, *annotations: AnnotationInput) -> None:
        self._add(self._annotations, "annotations", image, annotations)

    def predict(self, image: str, *predictions: AnnotationInput) -> None:
        self._add(self._predictions, "predictions", image, predictions)

    def _add(
        self,
        buffer: dict[str, list[AnnotationInput]],
        kind: str,
        image: str,
        items: Sequence[AnnotationInput],
    ) -> None:
        if image in self._sent[kind]:
            raise ValidationFailed(
                f"{image}'s {kind} were already sent by this batch; more would replace them", image=image
            )
        buffer.setdefault(image, []).extend(items)
        self._maybe_flush()

    def _maybe_flush(self) -> None:
        if len(self._annotations.keys() | self._predictions.keys()) >= self.size:
            self.flush()

    def flush(self) -> None:
        if not (self._annotations or self._predictions):
            return
        done = self.project.save_batch(
            annotations=self._annotations,
            predictions=self._predictions,
            mark_reviewed=self.mark_reviewed,
            origin=self.origin,
        )
        self._sent["annotations"] |= self._annotations.keys()
        self._sent["predictions"] |= self._predictions.keys()
        self._annotations, self._predictions = {}, {}
        self.saved = BatchSaved(
            images=self.saved.images + done.images,
            annotations=self.saved.annotations + done.annotations,
            predictions=self.saved.predictions + done.predictions,
        )

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if kind is None:
            self.flush()
