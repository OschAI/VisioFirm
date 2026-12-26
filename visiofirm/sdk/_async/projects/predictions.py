"""Models at work on a project: suggestions, detection, segmentation and OCR."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import JsonValue

from visiofirm.schemas.assists import DetectOut
from visiofirm.schemas.base import BOX_THRESHOLD, Deleted
from visiofirm.schemas.ocr import OcrResult, ReadingOrderResult, TextSearch
from visiofirm.schemas.predictions import Accepted
from visiofirm.schemas.segment import SegmentOut
from visiofirm.sdk._async.jobs import AsyncJob
from visiofirm.sdk._async.projects.base import AsyncProjectCalls
from visiofirm.sdk._http import Json, Query
from visiofirm.sdk._shared import listed, ocr_body, preannotate_body
from visiofirm.sdk.models import one


class AsyncPredictionCalls(AsyncProjectCalls):
    """Models at work on a project: suggestions, detection, segmentation and OCR."""

    async def preannotate(
        self,
        *,
        mode: str = "zero-shot",
        model: str = "tiny",
        device: str = "auto",
        box_threshold: float = BOX_THRESHOLD,
        segmenter: str = "auto",
        images: Iterable[str] | None = None,
        classes: Iterable[str] | None = None,
        prompt_map: Mapping[str, str] | None = None,
        task: str | None = None,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
    ) -> AsyncJob:
        """Queue AI pre-annotation and return the job handle.

        By default it covers every image the first task (or ``task``) has
        nothing on yet, for every class of it; ``images`` and ``classes``
        narrow that, and ``prompt_map`` gives the detector a better phrase for a class.
        On an OCR task ``mode="ocr"`` reads text with ``engine`` and ``languages``
        (see :meth:`ocr`).
        """
        body = preannotate_body(
            mode=mode,
            model=model,
            device=device,
            box_threshold=box_threshold,
            segmenter=segmenter,
            images=images,
            classes=classes,
            prompt_map=prompt_map,
            task=task,
            engine=engine,
            languages=languages,
            granularity=granularity,
        )
        return self._job(
            await self.client._call("POST", "/projects/{name}/predictions", self._path(), json=body)
        )

    async def ocr(
        self,
        *,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
        images: Iterable[str] | None = None,
        task: str | None = None,
    ) -> AsyncJob:
        """Pre-annotate the project's images with text regions, as suggestions.

        ``project.ocr(languages=["fr"]).wait()`` reads every pending image with
        ``engine`` (RapidOCR by default) and stores the regions in reading order.
        """
        return await self.preannotate(
            mode="ocr",
            engine=engine,
            languages=languages,
            granularity=granularity,
            images=images,
            task=task,
        )

    async def read_text(
        self,
        filename: str,
        *,
        region: Mapping[str, JsonValue] | Sequence[float] | None = None,
        engine: str = "auto",
        languages: Iterable[str] | None = None,
        granularity: str = "line",
        task: str | None = None,
    ) -> OcrResult:
        """Read text on one image, or inside ``region`` ([x, y, w, h] or a geometry), now.

        Nothing is stored; returns the regions and their joined text.
        """
        body = ocr_body(region=region, engine=engine, languages=languages, granularity=granularity, task=task)
        return one(
            OcrResult,
            await self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/ocr",
                self._path(filename=filename),
                json=body,
            ),
        )

    async def set_reading_order(
        self, filename: str, annotation_ids: Iterable[int], *, task: str | None = None
    ) -> ReadingOrderResult:
        """Number one image's text regions 1..n in the order given."""
        body = {"annotation_ids": [int(i) for i in annotation_ids], "task": task}
        return one(
            ReadingOrderResult,
            await self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/reading-order",
                self._path(filename=filename),
                json=body,
            ),
        )

    async def search_text(self, q: str, *, limit: int = 200, task: str | None = None) -> TextSearch:
        """Find every annotation or suggestion whose transcription contains ``q``."""
        found = await self.client._call(
            "GET",
            "/projects/{name}/text",
            self._path(),
            params={"q": q, "limit": limit, "task": task},
        )
        return one(TextSearch, found)

    async def accept_predictions(
        self,
        *,
        min_confidence: float | None = None,
        video_id: int | None = None,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> Accepted:
        """Accept suggestions: ``annotation_ids`` however unsure, else from ``min_confidence`` (0.5) up."""
        body = {
            "min_confidence": min_confidence,
            "video_id": video_id,
            "images": listed(images),
            "annotation_ids": listed(annotation_ids),
            "classes": listed(classes),
            "origin": origin,
            "run_id": run_id,
            "dry_run": dry_run,
        }
        return one(
            Accepted,
            await self.client._call(
                "POST", "/projects/{name}/predictions/accept", self._path(), params={"task": task}, json=body
            ),
        )

    async def discard_predictions(
        self,
        *,
        images: Iterable[str] | None = None,
        annotation_ids: Iterable[int] | None = None,
        classes: Iterable[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        max_confidence: float | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> Deleted:
        """Throw suggestions away, e.g. ``discard_predictions(classes=["person"])``.

        An empty ``images``, ``annotation_ids`` or ``classes`` matches nothing, as with the other
        bulk calls; ``None`` matches everything. ``run_id`` limits it to one run, ``origin``
        to one source (``*`` is a wildcard).
        """
        image_list, id_list, class_list = listed(images), listed(annotation_ids), listed(classes)
        if [] in (image_list, id_list, class_list):
            return one(Deleted, {"deleted": 0, "dry_run": dry_run, "would_delete": 0 if dry_run else None})
        params: Query = {
            "image": image_list or [],
            "annotation_id": id_list or [],
            "class": class_list or [],
            "origin": origin,
            "task": task,
            "run_id": run_id,
            "dry_run": dry_run,
            "max_confidence": max_confidence,
        }
        return one(
            Deleted,
            await self.client._call("DELETE", "/projects/{name}/predictions", self._path(), params=params),
        )

    async def detect(
        self,
        filename: str,
        *,
        prompt: str | None = None,
        classes: Iterable[str] | None = None,
        prompt_map: Mapping[str, str] | None = None,
        mode: Literal["zero-shot", "custom-model", "clip"] = "zero-shot",
        model: str = "tiny",
        box_threshold: float = BOX_THRESHOLD,
        save_as_predictions: bool = False,
        device: str = "auto",
        task: str | None = None,
    ) -> DetectOut:
        """Run the detector on one image now (CLIP on a classification project); nothing is kept unless asked."""
        body: dict[str, JsonValue] = {
            "prompt": prompt,
            "classes": listed(classes),
            "prompt_map": dict(prompt_map) if prompt_map is not None else None,
            "mode": mode,
            "model": model,
            "device": device,
            "box_threshold": box_threshold,
            "save_as_predictions": save_as_predictions,
        }
        return one(
            DetectOut,
            await self.client._call(
                "POST",
                "/projects/{name}/images/{filename}/detect",
                self._path(filename=filename),
                params={"task": task},
                json=body,
            ),
        )

    async def segment(
        self,
        filename: str,
        *,
        points: Sequence[tuple[float, float]] | None = None,
        labels: Sequence[int] | None = None,
        box: tuple[float, float, float, float] | None = None,
        box3d: bool = False,
        mask: bool = False,
        whole_object: bool = False,
        model: str | None = None,
    ) -> SegmentOut:
        """The object under clicks (``labels`` 1 keep, 0 exclude) or in a box ``(x1, y1, x2, y2)``;
        with ``box3d`` also its metric 3D box from the depth map, with ``mask`` its pixels as RLE.
        ``whole_object`` prefers the whole object to its best-scored part; ``model`` is the depth
        model ``box3d`` uses."""
        clicks = [list(p) for p in points or []]
        body: dict[str, Json] = {
            "points": clicks,
            "labels": list(labels or [1] * len(clicks)),
            "box": list(box) if box else None,
            "box3d": box3d,
            "mask": mask,
            "whole_object": whole_object,
            "model": model,
        }
        return one(
            SegmentOut,
            await self.client._call(
                "POST", "/projects/{name}/images/{filename}/segment", self._path(filename=filename), json=body
            ),
        )
