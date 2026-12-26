# Written by tools/sync_sdk.py from visiofirm/sdk/_async/records.py: edit that file, then run the script again.
"""Answers that know where they came from: ``image.annotations()``, ``run.evaluate()``.

Each is the model the API documents (see :mod:`visiofirm.sdk.models`), with the
calls about it as methods.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Literal, Self

from pydantic import BaseModel, JsonValue, PrivateAttr

from visiofirm import schemas
from visiofirm.core.frame_address import is_frame
from visiofirm.domain import QueueKind, Stage
from visiofirm.errors import ValidationFailed
from visiofirm.sdk.models import AnnotationInput, Record, tied

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

    from visiofirm.sdk._sync.admin import Admin
    from visiofirm.sdk._sync.projects.project import Project


class ProjectRecord(Record):
    """An answer read through a project."""

    _project: Project | None = PrivateAttr(default=None)

    def bind(self, project: Project) -> Self:
        self._project = project
        return self

    def __reduce__(self) -> tuple[Callable[[type[BaseModel]], BaseModel], tuple[type[BaseModel]], object]:
        if self._project is not None:
            raise tied(self)
        return super().__reduce__()

    @property
    def project(self) -> Project:
        if self._project is None:
            raise RuntimeError(f"This {type(self).__name__} was not read through a project")
        return self._project


class Item(ProjectRecord):
    """What a project asks its questions about, an image or a video: its answers and metadata."""

    id: int

    def _item_id(self) -> int:
        return self.id

    @property
    def meta(self) -> dict[str, JsonValue]:
        """Read-only item metadata (device, site, shift...), read with the item's response."""
        return (self.response()).meta

    def set_meta(self, meta: Mapping[str, JsonValue], *, replace: bool = False) -> schemas.ItemMetaOut:
        return self.project.set_meta(self._item_id(), meta, replace=replace)

    def response(self, *, set: int | None = None, set_id: int | None = None) -> schemas.ItemResponseOut:
        """The item's answers (item fields, video events and segments) for the final set or a pass."""
        return self.project.response(self._item_id(), set=set, set_id=set_id)

    def validate_response(
        self,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
    ) -> schemas.ResponseValidation:
        return self.project.validate_response(
            self._item_id(), values=values, events=events, segments=segments, set=set, set_id=set_id
        )

    def respond(
        self,
        *,
        values: Mapping[str, JsonValue] | None = None,
        events: Sequence[object] | None = None,
        segments: Sequence[object] | None = None,
        set: int | None = None,
        set_id: int | None = None,
        draft: bool = False,
        if_match: str | None = None,
        schema_version: int | None = None,
        origin: str | None = None,
        confidence: float | None = None,
        run_id: str | None = None,
    ) -> schemas.ItemResponseOut:
        """Write the item's answers (item fields and, on video, timeline events/segments)."""
        return self.project.respond(
            self._item_id(),
            values=values,
            events=events,
            segments=segments,
            set=set,
            set_id=set_id,
            draft=draft,
            if_match=if_match,
            schema_version=schema_version,
            origin=origin,
            confidence=confidence,
            run_id=run_id,
        )


class Image(Item, schemas.ImageOut):
    """One image of a project, as the image browser lists it, and what you can do with it.

    In a video project these are frames, and the questions are about the video:
    answer those through :meth:`Project.videos`.
    """

    def _item_id(self) -> int:
        if is_frame(self.filename):  # a frame's id is not its video's
            raise ValidationFailed(
                "A frame has no answers or metadata of its own: use its video, from project.videos()",
                image=self.filename,
            )
        return self.id

    def annotations(self, *, ref: str | None = None, task: str | None = None) -> schemas.AnnotationPage:
        return self.project.annotations(self.filename, ref=ref, task=task)

    def save_annotations(
        self,
        annotations: Sequence[AnnotationInput],
        *,
        mark_reviewed: bool = True,
        draft: bool = False,
        if_match: str | None = None,
        task: str | None = None,
        ref: str | None = None,
        stage: Stage | None = None,
    ) -> schemas.SaveResult:
        return self.project.save_annotations(
            self.filename,
            annotations,
            mark_reviewed=mark_reviewed,
            draft=draft,
            if_match=if_match,
            task=task,
            ref=ref,
            stage=stage,
        )

    def save_predictions(
        self,
        predictions: Sequence[AnnotationInput],
        *,
        replace: bool = True,
        task: str | None = None,
        run_id: str | None = None,
        origin: str | None = None,
        if_match: str | None = None,
    ) -> schemas.SaveResult:
        return self.project.save_predictions(
            self.filename,
            predictions,
            replace=replace,
            task=task,
            run_id=run_id,
            origin=origin,
            if_match=if_match,
        )

    def claim(self) -> schemas.ImageTask:
        return self.project.claim(self.filename)

    def skip(self, reason: str = "", *, kind: QueueKind = "annotate") -> schemas.ImageTask:
        return self.project.skip(self.filename, reason, kind=kind)

    def accept(self) -> schemas.ImageTask:
        return self.project.review(self.filename, "accept")

    def reject(
        self, reason: str, *, category: schemas.IssueCategory | None = None, assignee: str | None = None
    ) -> schemas.ImageTask:
        """Send it back for rework, to ``assignee`` if given; ``reason`` becomes an issue on the image."""
        return self.project.review(self.filename, "reject", reason, category=category, assignee=assignee)

    def render(
        self,
        *,
        overlay: str = "both",
        max_side: int = 1024,
        crop: Sequence[float] | None = None,
        numbered: bool = True,
        ref: str | None = None,
    ) -> PILImage:
        """The image with its annotations drawn and numbered, as a PIL image; those of a version with ``ref``."""
        from PIL import Image as PIL

        jpeg = self.project.render(
            self.filename, overlay=overlay, max_side=max_side, crop=crop, numbered=numbered, ref=ref
        )
        return PIL.open(io.BytesIO(jpeg))

    def text(self) -> str:
        """OCR: the image's transcriptions in reading order, joined by newlines.

        Accepted annotations are used when they carry text; otherwise the
        predictions' transcriptions are.
        """
        page = self.annotations()
        items = [a for a in page.annotations if a.text]
        if not items:
            items = [a for a in page.predictions if a.text]
        items.sort(key=lambda a: (a.reading_order is None, a.reading_order or 0, a.id or 0))
        return "\n".join(a.text or "" for a in items)

    def read_text(
        self,
        *,
        region: Mapping[str, JsonValue] | Sequence[float] | None = None,
        engine: str = "auto",
        languages: Sequence[str] | None = None,
        granularity: str = "line",
        task: str | None = None,
    ) -> schemas.OcrResult:
        """OCR this image (or one region of it) now: ``image.read_text(region=[x, y, w, h])``."""
        return self.project.read_text(
            self.filename,
            region=region,
            engine=engine,
            languages=languages,
            granularity=granularity,
            task=task,
        )

    def track_time(self, seconds: float) -> schemas.TimeRecorded:
        """Report active seconds spent on this image visit."""
        return self.project.log_time(self.filename, seconds)


class Video(Item, schemas.VideoOut):
    """One video of a project: its frames, tracks and annotations, and what was answered about it::

    for video in project.videos():
        video.respond(values={"weather": "rain"})
    """

    def frames(self) -> list[schemas.FrameOut]:
        return self.project.video_frames(self.id)

    def annotations(self, *, task: str | None = None) -> dict[int, schemas.FrameAnnotations]:
        return self.project.video_annotations(self.id, task=task)

    def tracks(self) -> list[Track]:
        return self.project.tracks(self.id)

    def accept_predictions(
        self,
        *,
        min_confidence: float = 0.5,
        classes: Iterable[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        task: str | None = None,
        dry_run: bool = False,
    ) -> schemas.Accepted:
        """Keep the tracked boxes of this video at or above ``min_confidence`` as annotations."""
        return self.project.accept_predictions(
            video_id=self.id,
            min_confidence=min_confidence,
            classes=classes,
            origin=origin,
            run_id=run_id,
            task=task,
            dry_run=dry_run,
        )


class Queue(ProjectRecord, schemas.QueueOut):
    """Your queue in a project: ``project.queue().next()``."""

    def next(self) -> schemas.ImageTask | None:
        """Claim the next image of the queue; None when there is none for you."""
        found = self.project.next_task(self.kind)
        return found.image


class Track(ProjectRecord, schemas.TrackOut):
    """A persistent video track: ``video.tracks()``; change it with ``set`` or ``update``."""

    def update(
        self,
        *,
        label: str | None = None,
        attributes: Mapping[str, JsonValue] | None = None,
        etags: Mapping[int, str] | None = None,
        task: str | None = None,
    ) -> Track:
        """Change its label and/or per-track attribute values; ``task`` holds its class (default: the first)."""
        return self.project.update_track(self.id, label=label, attributes=attributes, etags=etags, task=task)

    def split(self, at_frame: int, *, etags: Mapping[int, str] | None = None) -> schemas.TrackChanged:
        """Put what it has from ``at_frame`` on to a new track, which is the answer's ``track``."""
        return self.project.split_track(self.id, at_frame, etags=etags)

    def merge(self, into: int, *, etags: Mapping[int, str] | None = None) -> schemas.TrackChanged:
        """Put all of it on the track with the id ``into``; this one is gone."""
        return self.project.merge_tracks(self.id, into, etags=etags)

    def delete(self, *, etags: Mapping[int, str] | None = None) -> schemas.TrackChanged:
        """Delete it with all its objects, on every frame."""
        return self.project.delete_track(self.id, etags=etags)

    def set(
        self,
        attr: str,
        value: JsonValue = None,
        *,
        from_frame: int | None = None,
        until: Literal["next", "end", "frame"] = "next",
        task: str | None = None,
    ) -> schemas.TrackAttributeOut:
        """Set one attribute on this track.

        A track-scoped attribute changes every frame. A frame-scoped one changes
        from ``from_frame`` for this frame only (``until="frame"``), until the
        next change (``"next"``, the default), or to the track's end (``"end"``).
        """
        result = self.project.set_track_attribute(
            self.id, attr, value, from_frame=from_frame, until=until, task=task
        )
        if result.scope == "track":
            if result.value is None:
                self.attributes.pop(attr, None)
            else:
                self.attributes[attr] = result.value
        return result


class Run(ProjectRecord, schemas.PredictionRunOut):
    """A model run: ``project.runs()``; evaluate it with :meth:`evaluate`."""

    def evaluate(
        self,
        *,
        task: str | None = None,
        baseline_run_id: str | None = None,
        iou_threshold: float = 0.5,
        confidence_threshold: float = 0.0,
    ) -> schemas.EvaluationOut:
        """Measure this run against the Final annotations (optionally beside a baseline run)."""
        return self.project.evaluate_run(
            self.id,
            task=task,
            baseline_run_id=baseline_run_id,
            iou_threshold=iou_threshold,
            confidence_threshold=confidence_threshold,
        )


class Incident(Record, schemas.IncidentDetail):
    """An unexpected error, grouped by where it happens, and what an administrator does with it:
    ``incident.resolve()``. ``latest`` is filled when it was read on its own."""

    latest: schemas.IncidentEvent | None = None
    _admin: Admin | None = PrivateAttr(default=None)

    def __reduce__(self) -> tuple[Callable[[type[BaseModel]], BaseModel], tuple[type[BaseModel]], object]:
        if self._admin is not None:
            raise tied(self)
        return super().__reduce__()

    def bind(self, admin: Admin) -> Self:
        self._admin = admin
        return self

    @property
    def admin(self) -> Admin:
        if self._admin is None:
            raise RuntimeError("This incident was not read through client.admin")
        return self._admin

    def resolve(self) -> Incident:
        """Mark it fixed; it reopens if it happens again on a newer release."""
        return self.admin.set_incident_status(self.id, "resolved")

    def ignore(self) -> Incident:
        return self.admin.set_incident_status(self.id, "ignored")

    def reopen(self) -> Incident:
        return self.admin.set_incident_status(self.id, "open")

    def events(self, *, limit: int = 50) -> list[schemas.IncidentEvent]:
        return self.admin.incident_events(self.id, limit=limit)

    def github_issue(self) -> schemas.GithubIssue:
        return self.admin.github_issue(self.id)


class ImagePage(BaseModel):
    """One page of :meth:`Project.images`, read by the iterator (never returned, so not a Record)."""

    items: list[Image]
    next_cursor: str | None = None
