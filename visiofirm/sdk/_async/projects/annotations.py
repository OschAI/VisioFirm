"""The annotations of a project's images: reading, saving, relabelling and deleting them."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from pydantic import JsonValue

from visiofirm.domain import Stage
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.annotations import AnnotationOut, AnnotationPage, BulkChange, SaveResult
from visiofirm.schemas.assists import UndoResult
from visiofirm.schemas.base import Deleted
from visiofirm.schemas.batch import BatchSaved
from visiofirm.sdk._async.batch import AsyncBatch
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._shared import scope
from visiofirm.sdk.models import AnnotationInput, annotation_json, one


class AsyncAnnotationCalls(AsyncProjectCalls):
    """The annotations of a project's images: reading, saving, relabelling and deleting them."""

    async def annotations(
        self, filename: str, *, ref: str | None = None, task: str | None = None
    ) -> AnnotationPage:
        """Human annotations and model suggestions for one image: every task's, or ``task``'s only;
        ``ref`` reads a tag, branch or commit."""
        return one(
            AnnotationPage,
            await self.client._call(
                "GET",
                "/projects/{name}/images/{filename}/annotations",
                self._path(filename=filename),
                params={"ref": ref, "task": task},
            ),
        )

    async def save_annotations(
        self,
        filename: str,
        annotations: Sequence[AnnotationInput],
        *,
        mark_reviewed: bool = True,
        draft: bool = False,
        if_match: str | None = None,
        task: str | None = None,
        ref: str | None = None,
        stage: Stage | None = None,
    ) -> SaveResult:
        """Replace everything on one image, or with ``task`` that task's only; ``if_match`` (an ETag
        you read) refuses it if someone changed it since. An annotation may name its own ``task``.
        ``draft`` keeps work in progress: the image stays unreviewed and items with a confidence
        stay suggestions. ``ref`` writes to that branch instead of main. With ``stage``, the one you
        read the image at, an approval sent twice does not accept its own submission. Classes must exist."""
        body: dict[str, JsonValue] = {
            "annotations": [annotation_json(a) for a in annotations],
            "mark_reviewed": mark_reviewed,
            "draft": draft,
            "stage": stage,
        }
        saved = await self.client._call(
            "PUT",
            "/projects/{name}/images/{filename}/annotations",
            self._path(filename=filename),
            params={"task": task, "ref": ref},
            json=body,
            headers={"If-Match": if_match} if if_match else None,
        )
        return one(SaveResult, saved)

    async def save_predictions(
        self,
        filename: str,
        predictions: Sequence[AnnotationInput],
        *,
        replace: bool = True,
        task: str | None = None,
        run_id: str | None = None,
        origin: str | None = None,
        if_match: str | None = None,
    ) -> SaveResult:
        """Suggestions for a person to review; human annotations are never touched. With ``task``,
        they are that task's, and only its earlier suggestions are replaced. Without ``run_id``
        a new model run is recorded. ``origin`` names who proposed them, e.g. ``model:mine``."""
        body: dict[str, JsonValue] = {
            "predictions": [annotation_json(p) for p in predictions],
            "replace": replace,
            "run_id": run_id,
            "origin": origin,
        }
        saved = await self.client._call(
            "PUT",
            "/projects/{name}/images/{filename}/predictions",
            self._path(filename=filename),
            params={"task": task},
            json=body,
            headers={"If-Match": if_match} if if_match else None,
        )
        return one(SaveResult, saved)

    def batch(self, *, size: int = 100, mark_reviewed: bool = True, origin: str | None = None) -> AsyncBatch:
        """Buffer annotation writes and send them ``size`` images per request::

        async with project.batch() as batch:
            for name, boxes in detections.items():
                await batch.predict(name, *boxes)
        """
        return AsyncBatch(self._whole, size=size, mark_reviewed=mark_reviewed, origin=origin)

    async def save_batch(
        self,
        *,
        annotations: Mapping[str, Sequence[AnnotationInput]] | None = None,
        predictions: Mapping[str, Sequence[AnnotationInput]] | None = None,
        mark_reviewed: bool = True,
        origin: str | None = None,
        task: str | None = None,
        draft: bool = False,
        if_match: Mapping[str, str] | None = None,
        ref: str | None = None,
        stage: Mapping[str, Stage] | None = None,
    ) -> BatchSaved:
        """Several images in one request: each image's annotations, or suggestions, replaced by those given.

        ``draft`` and ``ref`` are those of :meth:`save_annotations`; ``if_match``
        gives the ETag each image was read with, and one changed since refuses them all;
        ``stage`` the stage each was read at.
        """

        def by_image(given: Mapping[str, Sequence[AnnotationInput]] | None) -> dict[str, JsonValue]:
            return {image: [annotation_json(a) for a in items] for image, items in (given or {}).items()}

        body: dict[str, JsonValue] = {
            "annotations": by_image(annotations),
            "predictions": by_image(predictions),
            "mark_reviewed": mark_reviewed,
            "origin": origin,
            "draft": draft,
            "if_match": dict(if_match or {}),
            "ref": ref,
            "stage": dict(stage or {}),
        }
        saved = await self.client._call(
            "POST", "/projects/{name}/annotations/batch", self._path(), params={"task": task}, json=body
        )
        return one(BatchSaved, saved)

    async def label_map(self, filename: str, *, predictions: bool = False) -> bytes:
        """A Semantic Segmentation image's label map as an indexed PNG: index ``i + 1`` is
        ``classes[i]``, 0 unlabelled; ``predictions`` for the model's instead."""
        found = await self.client._call(
            "GET",
            "/projects/{name}/images/{filename}/mask",
            self._path(filename=filename),
            params={"predictions": predictions},
        )
        return found if isinstance(found, bytes) else b""

    async def set_label_map(
        self, filename: str, png: bytes | str | Path, *, draft: bool = False, if_match: str | None = None
    ) -> SaveResult:
        """Replace a Semantic Segmentation image's annotations with a label PNG (indexed or
        greyscale, the image's size; 0 and 255 unlabelled). ``draft`` keeps it unreviewed."""
        data = png if isinstance(png, bytes) else await self.client._on_disk(Path(png).read_bytes)
        saved = await self.client._call(
            "PUT",
            "/projects/{name}/images/{filename}/mask",
            self._path(filename=filename),
            files=[("file", ("labels.png", data, "image/png"))],
            params={"draft": draft},
            headers={"If-Match": if_match} if if_match else None,
        )
        return one(SaveResult, saved)

    async def delete_annotations(
        self,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
        image: str | None = None,
        video_id: int | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        predictions: bool | None = None,
        mine_only: bool = False,
    ) -> BulkChange | Deleted:
        """Delete annotations matching every filter given (``kind``: predictions, annotations or all;
        ``origin`` takes a ``*``).

        With ``dry_run`` nothing changes and the reply counts the matches per class.
        The 1.4 keywords (``image``, ``video_id`` with a frame range,
        ``predictions``, ``mine_only``) still work, and are not combined with the others.
        """
        legacy = {
            "image": image,
            "video_id": video_id,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "predictions": predictions,
            "mine_only": mine_only or None,
        }
        if any(v is not None for v in legacy.values()):
            if kind != "all" or (images, annotation_ids, classes, origin, run_id) != (None,) * 5:
                raise ValidationFailed("Give either the 1.4 keywords or the others, not both")
            return one(
                Deleted,
                await self.client._call(
                    "DELETE",
                    "/projects/{name}/annotations",
                    self._path(),
                    params={**legacy, "task": task, "dry_run": dry_run},
                ),
            )
        body = scope(
            images, annotation_ids, classes, kind=kind, origin=origin, run_id=run_id, dry_run=dry_run
        )
        deleted = await self.client._call(
            "POST", "/projects/{name}/annotations/delete", self._path(), params={"task": task}, json=body
        )
        return one(BulkChange, deleted)

    async def relabel(
        self,
        to: str,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        kind: str = "all",
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> BulkChange:
        """Give matching annotations the class ``to``, e.g. ``relabel("car", classes=["van"])``."""
        body = {
            **scope(
                images, annotation_ids, classes, kind=kind, origin=origin, run_id=run_id, dry_run=dry_run
            ),
            "to": to,
        }
        return one(
            BulkChange,
            await self.client._call(
                "POST", "/projects/{name}/annotations/relabel", self._path(), params={"task": task}, json=body
            ),
        )

    async def update_annotation(
        self, annotation_id: int, *, if_match: str | None = None, **changes: JsonValue
    ) -> AnnotationOut:
        """Change one annotation or suggestion: ``label``, ``bbox``, ``rotation``, ``segmentation``, ``box3d``."""
        return one(
            AnnotationOut,
            await self.client._call(
                "PATCH",
                "/projects/{name}/annotations/{annotation_id}",
                self._path(annotation_id=annotation_id),
                json=changes,
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    async def delete_annotation(self, annotation_id: int, *, if_match: str | None = None) -> AnnotationOut:
        return one(
            AnnotationOut,
            await self.client._call(
                "DELETE",
                "/projects/{name}/annotations/{annotation_id}",
                self._path(annotation_id=annotation_id),
                headers={"If-Match": if_match} if if_match else None,
            ),
        )

    async def undo_agent_session(
        self, session_id: str, *, dry_run: bool = False, force: bool = False
    ) -> UndoResult:
        """Put back every image an agent session changed (images a person edited since are kept, unless ``force``)."""
        return one(
            UndoResult,
            await self.client._call(
                "POST",
                "/projects/{name}/agent-sessions/{session_id}/undo",
                self._path(session_id=session_id),
                json={"dry_run": dry_run, "force": force},
            ),
        )
