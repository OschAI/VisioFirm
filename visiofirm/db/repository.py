"""Project persistence.

Every read and write for one project, expressed in SQLAlchemy Core so the same
statements run on SQLite and PostgreSQL. A repository is a project id plus the
folder its media lives in: cheap to construct, safe to hold per request.

Three things are no longer written twice, which is most of the size difference
against the pre-1.4 model layer:

* Annotations and predictions share one table, so one mapper, one insert and
  one delete path cover both.
* :meth:`ProjectRepository.replace_annotations` is the single definition of
  "save what the annotator drew". There used to be two divergent copies -- one
  in the model, one in the route -- and the route's copy silently dropped
  ``user_id``, which is why annotator initials never appeared in the UI.
* Deduplication uses the frozen dataclasses' own structural equality instead of
  hand-built tuple keys.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Literal, Self

from sqlalchemy import (
    Column,
    Connection,
    Table,
    and_,
    case,
    delete,
    exists,
    func,
    insert,
    literal,
    null,
    or_,
    select,
    update,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import ColumnElement, Select
from sqlalchemy.sql.expression import ScalarSelect

from visiofirm.annotypes import get_type
from visiofirm.db.engine import among, connection, insert_ignore, is_sqlite, lock_rows, transaction
from visiofirm.db.tables import (
    _now,
    agent_session,
    annotation,
    annotation_flag,
    annotation_set,
    as_utc,
    depth_map,
    frame,
    guide_version,
    image,
    image_comment,
    item_response,
    prediction_run,
    project,
    project_class,
    project_task,
    run_prediction,
    set_annotation,
    timeline_item,
    users,
    video,
    video_track,
)
from visiofirm.db.workflow import Holder, QueueScope, assignees, claims
from visiofirm.domain import (
    Annotation,
    AnnotationHead,
    FrameRecord,
    ImageRecord,
    ProjectTask,
    SetupType,
    Stage,
    VideoRecord,
    VideoTrack,
)
from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.fields import (
    AttributeDef,
    ClassSchema,
    dump_values,
    load_attribute_schema,
    load_values,
    reconcile_values,
)
from visiofirm.schemas import FilterNode
from visiofirm.skeletons import Skeleton, dump_skeleton, load_skeleton


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    name: str
    description: str
    setup_type: SetupType
    created_at: str
    annotation_style: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class DepthRecord:
    """Where one image's depth map lives and how to read it back as metres."""

    image_id: int
    path: str
    model: str
    min_depth: float
    max_depth: float
    width: int
    height: int
    # What the backend inferred about the camera, in pixels; None when it
    # inferred nothing and the viewer must assume a field of view.
    fx: float | None = None
    fy: float | None = None
    cx: float | None = None
    cy: float | None = None


@dataclass(frozen=True, slots=True)
class TrackFrameRow:
    """One annotation row of a track on one frame, for attribute edits."""

    annotation_id: int
    frame_number: int
    is_prediction: bool
    attributes: str | None


@dataclass(frozen=True, slots=True)
class ImageStatus:
    """One row of the annotation grid."""

    image_id: int
    path: str
    annotated: bool
    predicted: bool
    reviewed: bool
    reviewer_id: int | None


# The browser's three buckets: done (annotated or reviewed), predictions
# waiting for review, and untouched.
ImageStatusName = Literal["done", "pre_annotated", "unannotated"]


@dataclass(frozen=True, slots=True)
class ImageFilter:
    """What the image browser narrows a project to. ``None`` means "do not filter"."""

    annotated: bool | None = None
    predicted: bool | None = None
    reviewed: bool | None = None
    has_class: str | None = None
    min_confidence: float | None = None
    max_confidence: float | None = None
    min_boxes: int | None = None
    max_boxes: int | None = None
    flagged: bool | None = None
    origin: str | None = None
    search: str | None = None
    # OCR: images carrying a transcription (annotation or prediction) with this text.
    text: str | None = None
    status: ImageStatusName | None = None
    stage: Stage | None = None
    # One person's queue: what the "My queue" view and the Next button serve.
    queue: QueueScope | None = None
    # Attribute filters (``attr.<key>=value``), as (key, text) pairs.
    attrs: tuple[tuple[str, str], ...] = ()
    # Custom column filters: (column key, operator, value).
    columns: tuple[tuple[str, str, str], ...] = ()
    # A dataset split name (train, val, test...).
    split: str | None = None
    # The structured filter tree (``filter=`` JSON): class, attribute, tag,
    # annotator, reviewer, status, confidence, agreement, comments, size,
    # origin, updated, similarity and nested AND/OR/NOT groups.
    rules: FilterNode | None = None


ImageOrder = Literal["id", "-id", "name", "-name"] | str


SetStatus = Literal["draft", "submitted"]


@dataclass(frozen=True, slots=True)
class SetOwner:
    """One person's annotation set on an image, as the browser lists it."""

    user_id: int
    status: SetStatus


@dataclass(frozen=True, slots=True)
class AnnotationSetRecord:
    """One person's own annotation of one image."""

    set_id: int
    image_id: int
    owner_id: int
    owner_name: str
    status: SetStatus
    objects: int
    updated_at: datetime
    submitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class ImageRow:
    """One image as the browser lists it: geometry, status, and what its columns show."""

    image_id: int
    path: str
    width: int
    height: int
    annotated: bool
    predicted: bool
    reviewed: bool
    reviewer_id: int | None
    objects: int = 0
    predictions: int = 0
    max_confidence: float | None = None
    # The model or agent behind the image's predictions (or the ones accepted
    # from it): an ``origin`` such as "model:yolo11n" or "agent:<session>".
    pre_annotator: str | None = None
    classes: tuple[str, ...] = ()
    # OCR: the transcriptions joined in reading order; None when the image has none.
    text: str | None = None
    updated_at: datetime | None = None
    open_flags: int = 0
    # Who annotated the image on their own, and whether they submitted.
    annotators: tuple[SetOwner, ...] = ()
    open_comments: int = 0
    agreement: float | None = None
    agreement_ai: float | None = None
    stage: Stage = "new"
    # Open tasks on the image, and who has it open now.
    assignees: tuple[Holder, ...] = ()
    claims: tuple[Holder, ...] = ()
    # Issue threads still open; with the open flags, the image's open issues.
    open_issue_threads: int = 0
    # The sort value of the last sort (custom column, updated, confidence...), for the page cursor.
    sort_value: float | str | int | None = None
    # Lowest prediction confidence, and how unsure predictions are on average (0..1).
    min_confidence: float | None = None
    uncertainty: float | None = None
    # The split assigned in bulk; None when unassigned.
    split: str | None = None


_EMPTY_DETAILS = ImageRow(
    image_id=0, path="", width=0, height=0, annotated=False, predicted=False, reviewed=False, reviewer_id=None
)


@dataclass(frozen=True, slots=True)
class TextRow:
    """One transcription matched by a project's text search."""

    image_path: str
    image_id: int
    annotation_id: int
    text: str
    label: str
    reading_order: int | None
    confidence: float | None
    origin: str | None
    task_id: int | None


@dataclass(frozen=True, slots=True)
class ImageCounts:
    total: int
    done: int
    pre_annotated: int
    unannotated: int


@dataclass(frozen=True, slots=True)
class ProjectTotals:
    images: int
    annotated: int
    reviewed: int


@dataclass(frozen=True, slots=True)
class ProjectStatistics:
    total_images: int
    annotated_images: int
    reviewed_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]

    @property
    def non_annotated_images(self) -> int:
        return max(0, self.total_images - self.annotated_images)


def _count(conn: Connection, table: Table, *conditions: ColumnElement[bool]) -> int:
    return conn.execute(select(func.count()).select_from(table).where(*conditions)).scalar_one()


def _geometry(item: Annotation) -> dict[str, float | str | int | None]:
    """The geometry columns for one annotation, and the task it is filed under.

    A box, polygon or mask, 3D box, or none; another registry type's geometry JSON.
    """
    box = item.box
    segmentation = list(item.polygon.points) if item.polygon else item.mask.as_values() if item.mask else None
    return {
        "x": box.x if box else None,
        "y": box.y if box else None,
        "width": box.width if box else None,
        "height": box.height if box else None,
        "rotation": item.rotation,
        "segmentation": json.dumps(segmentation) if segmentation is not None else None,
        "box3d": json.dumps(item.box3d.as_values()) if item.box3d else None,
        "geometry": item.geometry,
        "attributes": item.attributes,
        "text": item.text,
        "reading_order": item.reading_order,
        "text_meta": item.text_meta,
        "task_id": item.task_id,
        "track_id": item.track_id,
        "run_id": item.run_id,
    }


def _class_schema_row(row: RowMapping) -> ClassSchema:
    return ClassSchema(
        name=row["name"],
        attributes=tuple(load_attribute_schema(row.get("attributes"))),
        skeleton=load_skeleton(row.get("skeleton")),
        hotkey=row.get("hotkey"),
    )


def _task(row: RowMapping) -> ProjectTask:
    return ProjectTask(
        task_id=row["id"],
        key=row["key"],
        name=row["name"],
        type_key=row["type_key"],
        type_version=row["type_version"],
        config=row["config"],
        position=row["position"],
        archived=row["archived_at"] is not None,
    )


def _identity(item: Annotation) -> Annotation:
    """Strip row identity so two annotations compare by content alone."""
    return replace(item, annotation_id=None, image_id=None, user_id=None, origin=None, run_id=None)


def _like_literal(text: str) -> str:
    """``text`` matched literally inside a LIKE pattern escaped with a backslash."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _opt_float(value: object) -> float | None:
    return None if value is None else float(value)


def _later(first: datetime | None, second: datetime | None) -> datetime | None:
    """The later of two stored timestamps (either may be naive or absent)."""
    if first is None:
        return second
    if second is None:
        return first
    return second if as_utc(second) > as_utc(first) else first


def _isoformat(value: datetime | str | None) -> str:
    """Timestamps reach the API as strings; the drivers return datetimes."""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value or "")


def insert_task(
    conn: Connection,
    project_id: int,
    type_key: str,
    *,
    key: str | None = None,
    name: str | None = None,
    config: str = "{}",
    position: int = 0,
) -> int:
    """A task row of an annotation type, keyed and named after the type unless told; its id."""
    kind = get_type(type_key)
    return conn.execute(
        insert(project_task).values(
            project_id=project_id,
            key=key or kind.key,
            type_key=kind.key,
            type_version=kind.version,
            name=name or kind.label,
            config=config,
            position=position,
        )
    ).inserted_primary_key[0]


def insert_preset_task(conn: Connection, project_id: int, setup_type: SetupType) -> int:
    """Give a preset project its one task, of the preset's type, keyed by the type; its id."""
    return insert_task(conn, project_id, setup_type.preset_type or "")


class ProjectRepository:
    """Every read and write for a single project."""

    def __init__(self, project_id: int, root: str | Path, *, scope: ProjectTask | None = None) -> None:
        self.project_id = project_id
        self.root = Path(root)
        # Bound to one task, every class and annotation read and write is that
        # task's alone. Unbound, annotations are the whole project's, and
        # classes are its first task's -- which is all of a preset's.
        self.scope = scope
        # While :meth:`columns_once` is open, the images whose columns await it.
        self._stale_columns: set[int] | None = None

    # ------------------------------------------------------------------ setup
    @classmethod
    def create(
        cls,
        root: str | Path,
        *,
        name: str,
        setup_type: SetupType,
        org_id: int,
        description: str = "",
        created_by: int | None = None,
    ) -> ProjectRepository:
        """Register a new project owned by ``org_id`` and create its folder."""
        from visiofirm.settings_store import unused_project_id

        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        with transaction() as conn:
            result = conn.execute(
                insert(project).values(
                    folder=root.name,
                    name=name,
                    org_id=org_id,
                    created_by=created_by,
                    description=description,
                    setup_type=str(setup_type),
                    **({"id": unused_project_id()} if is_sqlite(conn) else {}),
                )
            )
            project_id = result.inserted_primary_key[0]
            if setup_type.preset_type is not None:
                insert_preset_task(conn, project_id, setup_type)
        return cls(project_id, root)

    @classmethod
    def open(cls, root: str | Path) -> ProjectRepository:
        """Open the project stored in ``root``, by its folder name."""
        root = Path(root)
        with connection() as conn:
            row = conn.execute(select(project.c.id).where(project.c.folder == root.name)).first()
        if row is None:
            raise NotFound("Project not found", project=root.name)
        return cls(row[0], root)

    @classmethod
    def catalogue(cls) -> list[tuple[str, ProjectInfo]]:
        """Every project on the install, newest first.

        Unscoped by design: this serves local scripting and the dashboard,
        which filters by membership afterwards. API routes never call it.
        """
        with connection() as conn:
            rows = (
                conn.execute(select(project).order_by(project.c.created_at.desc(), project.c.id.desc()))
                .mappings()
                .all()
            )
        return [
            (
                row["folder"],
                ProjectInfo(
                    name=row["name"],
                    description=row["description"],
                    setup_type=SetupType(row["setup_type"]),
                    created_at=_isoformat(row["created_at"]),
                    annotation_style=None,
                ),
            )
            for row in rows
        ]

    @classmethod
    def of(cls, source: ProjectRepository | str | Path) -> ProjectRepository:
        """Accept a repository or the folder one lives in.

        The scripting helpers take "a project" loosely, and this is the one
        place that difference is resolved.
        """
        if isinstance(source, cls):
            return source
        if isinstance(source, (str, Path)):
            return cls.open(source)
        raise ValidationFailed("Expected a project or its folder", got=type(source).__name__)

    @property
    def images_dir(self) -> Path:
        return self.root / "images"

    @property
    def videos_dir(self) -> Path:
        return self.root / "videos"

    def delete(self) -> None:
        """Remove the project row and what names it without a foreign key; cascades take the rest."""
        from visiofirm import settings_store, tokens

        with transaction() as conn:
            # A conversation is its user's, not the project's: one that deletes the
            # project it was about must still be there to report it.
            conn.execute(
                update(agent_session)
                .where(agent_session.c.project_id == self.project_id)
                .values(project_id=None)
            )
            settings_store.forget_project_conn(conn, self.project_id)
            tokens.forget_project_conn(conn, self.root.name)
            conn.execute(delete(project).where(project.c.id == self.project_id))

    # ------------------------------------------------------------ scoping
    def _images(self) -> Select:
        return select(image).where(image.c.project_id == self.project_id)

    def _owned_image_ids(self) -> Select:
        """Every image of the project, for a statement about all of it."""
        return select(image.c.id).where(image.c.project_id == self.project_id)

    def _owned(self) -> ColumnElement[bool]:
        """An annotation is this project's, for a statement about a few of them.

        Looked up from each annotation: against :meth:`_owned_image_ids`,
        SQLite would first list every image of the project.
        """
        return (
            exists()
            .where(image.c.id == annotation.c.image_id, image.c.project_id == self.project_id)
            .correlate(annotation)
        )

    def _touch_conn(self, conn: Connection, image_ids: Iterable[int | None]) -> None:
        """Mark images as just updated (annotation content changed)."""
        ids = list(dict.fromkeys(int(i) for i in image_ids if i is not None))
        if ids:
            conn.execute(
                update(image)
                .where(among(image.c.id, ids), image.c.project_id == self.project_id)
                .values(updated_at=_now())
            )

    def _refresh_columns_conn(
        self,
        conn: Connection,
        image_ids: Iterable[int | None] = (),
        *,
        video_ids: Iterable[int | None] = (),
    ) -> None:
        """Refresh custom column values for the items whose annotations or values changed."""
        ids = list(dict.fromkeys(int(i) for i in image_ids if i is not None))
        vids = list(dict.fromkeys(int(i) for i in video_ids if i is not None))
        if not ids and not vids:
            return
        if self._stale_columns is not None and not vids:
            self._stale_columns.update(ids)
            return
        from visiofirm.services.columns import materialise_items_conn

        if self.setup_type.media == "video":
            videos = set(vids)
            if ids:
                videos.update(
                    int(v)
                    for v in conn.execute(
                        select(frame.c.video_id).where(among(frame.c.image_id, ids)).distinct()
                    ).scalars()
                )
            materialise_items_conn(conn, self, "video", sorted(videos))
        else:
            materialise_items_conn(conn, self, "image", ids)

    @contextmanager
    def columns_once(self) -> Iterator[None]:
        """Writes to many images: refresh their column values together at the end, not at each write."""
        self._stale_columns = set()
        try:
            yield
            stale = self._stale_columns
        finally:
            self._stale_columns = None
        with transaction() as conn:
            self._refresh_columns_conn(conn, sorted(stale))

    def mark_changed(self, image_ids: Collection[int]) -> None:
        """After a write to these images' annotations that did not go through this class."""
        with transaction() as conn:
            self._touch_conn(conn, image_ids)
            self._refresh_columns_conn(conn, image_ids)

    def _affected_task_items_conn(self, conn: Connection, task_id: int) -> tuple[list[int], list[int]]:
        """Images and videos carrying any annotation, set object or timeline item of one task."""
        images: set[int] = set(
            int(i)
            for i in conn.execute(
                select(annotation.c.image_id).where(annotation.c.task_id == task_id)
            ).scalars()
            if i is not None
        )
        # Set objects belong to annotation sets, whose image carries the agreement column.
        images.update(
            int(i)
            for i in conn.execute(
                select(annotation_set.c.image_id)
                .join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
                .where(set_annotation.c.task_id == task_id)
            ).scalars()
            if i is not None
        )
        vids = [
            int(v)
            for v in conn.execute(
                select(timeline_item.c.video_id).where(timeline_item.c.task_id == task_id).distinct()
            ).scalars()
        ]
        if self.setup_type.media == "video":
            vids.extend(
                int(v)
                for v in conn.execute(
                    select(frame.c.video_id)
                    .join(annotation, annotation.c.image_id == frame.c.image_id)
                    .where(annotation.c.task_id == task_id)
                    .distinct()
                ).scalars()
            )
        return sorted(images), list(dict.fromkeys(vids))

    # ---------------------------------------------------------------- project
    def info(self) -> ProjectInfo:
        with connection() as conn:
            row = conn.execute(select(project).where(project.c.id == self.project_id)).mappings().first()
        if row is None:
            raise NotFound("Project metadata missing", project_id=self.project_id)
        style = None
        if row["annotation_style"]:
            try:
                style = json.loads(row["annotation_style"])
            except json.JSONDecodeError:
                style = None
        return ProjectInfo(
            name=row["name"],
            description=row["description"],
            setup_type=SetupType(row["setup_type"]),
            created_at=_isoformat(row["created_at"]),
            annotation_style=style,
        )

    @property
    def folder(self) -> str:
        return self.root.name

    @property
    def name(self) -> str:
        """Project name as stored, which may differ from the folder name."""
        return self.info().name

    @cached_property
    def setup_type(self) -> SetupType:
        """The preset the project was created from, for good; its media, not its geometry, which is each task's."""
        return self.info().setup_type

    # ------------------------------------------------------------------ tasks
    def tasks(self, *, archived: bool = False) -> list[ProjectTask]:
        """The project's tasks in their order; archived ones only when asked."""
        statement = select(project_task).where(project_task.c.project_id == self.project_id)
        if not archived:
            statement = statement.where(project_task.c.archived_at.is_(None))
        with connection() as conn:
            rows = conn.execute(statement.order_by(project_task.c.position, project_task.c.id)).mappings()
            return [_task(row) for row in rows]

    def task_named(self, key: str) -> ProjectTask:
        found = next((t for t in self.tasks(archived=True) if t.key == key), None)
        if found is None:
            raise NotFound("Task not found", task=key, tasks=[t.key for t in self.tasks()])
        return found

    @property
    def task(self) -> ProjectTask:
        """The task this repository is bound to, else the project's first: a preset's only one."""
        if self.scope is not None:
            return self.scope
        tasks = self.tasks()
        if not tasks:
            raise ValidationFailed("This project has no task yet: add one first", project=self.folder)
        return tasks[0]

    def for_task(self, task: ProjectTask | str) -> Self:
        """The same project -- or the same snapshot of it -- bound to one task (by record or key)."""
        bound = copy(self)
        bound.scope = self.task_named(task) if isinstance(task, str) else task
        return bound

    def add_task(self, key: str, type_key: str, name: str, config: str = "{}") -> ProjectTask:
        with transaction() as conn:
            position = conn.execute(
                select(func.coalesce(func.max(project_task.c.position), -1) + 1).where(
                    project_task.c.project_id == self.project_id
                )
            ).scalar_one()
            try:
                insert_task(
                    conn, self.project_id, type_key, key=key, name=name, config=config, position=position
                )
            except IntegrityError:
                raise Conflict("A task with this key already exists", task=key) from None
        return self.task_named(key)

    def update_task(
        self, key: str, *, name: str | None = None, config: str | None = None, position: int | None = None
    ) -> ProjectTask:
        """Rename a task, change its options or move it; ``None`` leaves a value as it is."""
        task = self.task_named(key)
        values = {k: v for k, v in (("name", name), ("config", config)) if v is not None}
        with transaction() as conn:
            if values:
                conn.execute(update(project_task).where(project_task.c.id == task.task_id).values(**values))
            if position is not None:
                order = [t.task_id for t in self.tasks(archived=True) if t.task_id != task.task_id]
                order.insert(max(0, min(position, len(order))), task.task_id)
                for index, task_id in enumerate(order):
                    conn.execute(
                        update(project_task).where(project_task.c.id == task_id).values(position=index)
                    )
        return self.task_named(key)

    def task_usage(self, key: str) -> dict[str, int]:
        """What a task holds: classes, annotations and predictions, and objects in people's sets."""
        task_id = self.task_named(key).task_id
        with connection() as conn:
            return {
                "classes": _count(conn, project_class, project_class.c.task_id == task_id),
                "annotations": _count(
                    conn, annotation, annotation.c.task_id == task_id, annotation.c.confidence.is_(None)
                ),
                "predictions": _count(
                    conn, annotation, annotation.c.task_id == task_id, annotation.c.confidence.is_not(None)
                ),
                "set_objects": _count(conn, set_annotation, set_annotation.c.task_id == task_id),
                "timeline_items": _count(conn, timeline_item, timeline_item.c.task_id == task_id),
            }

    def remove_task(self, key: str) -> None:
        """Delete a task with its classes; the service refuses one holding work (see :meth:`task_usage`)."""
        task = self.task_named(key)
        with transaction() as conn:
            conn.execute(delete(project_task).where(project_task.c.id == task.task_id))

    def archive_task(self, key: str, archived: bool = True) -> ProjectTask:
        """Hide a task and its work from the editor and exports, keeping both; or bring it back."""
        task = self.task_named(key)
        if archived and len(self.tasks()) == 1 and not task.archived:
            raise ValidationFailed("A project keeps at least one task", task=key)
        with transaction() as conn:
            conn.execute(
                update(project_task)
                .where(project_task.c.id == task.task_id)
                .values(archived_at=_now() if archived else None)
            )
            images, vids = self._affected_task_items_conn(conn, task.task_id)
            self._refresh_columns_conn(conn, images, video_ids=vids)
        return self.task_named(key)

    def _filed(self, items: Iterable[Annotation]) -> list[Annotation]:
        """Each annotation with the task it goes under.

        Bound, every one goes under the bound task. Unbound, one that names
        no task goes under the first -- a preset's only one -- and one that
        names an archived task, or another project's, is refused: writes
        replace only the active tasks' rows.
        """
        items = list(items)
        if self.scope is not None:
            return [replace(a, task_id=self.scope.task_id) for a in items]
        if not items:
            return []
        active = [t.task_id for t in self.tasks()]
        home = active[0] if active else self.task.task_id  # no task: self.task refuses
        for a in items:
            if a.task_id is not None and a.task_id not in active:
                raise ValidationFailed(
                    "That task is not one of this project's active tasks", task_id=a.task_id
                )
        return [a if a.task_id is not None else replace(a, task_id=home) for a in items]

    def in_scope(self, table: Table) -> ColumnElement[bool]:
        """Rows of the bound task; unbound, of every task not archived."""
        if self.scope is not None:
            return table.c.task_id == self.scope.task_id
        return self._of_active_tasks(table)

    def _of_active_tasks(self, table: Table) -> ColumnElement[bool]:
        """Rows of every task not archived, whatever task is bound."""
        return table.c.task_id.in_(
            select(project_task.c.id).where(
                project_task.c.project_id == self.project_id, project_task.c.archived_at.is_(None)
            )
        )

    def set_annotation_style(self, style: dict[str, object]) -> None:
        with transaction() as conn:
            conn.execute(
                update(project)
                .where(project.c.id == self.project_id)
                .values(annotation_style=json.dumps(style))
            )

    def set_details(self, *, name: str | None = None, description: str | None = None) -> None:
        """The display name and description; ``None`` leaves one as it is. The folder never changes."""
        values = {
            key: value for key, value in (("name", name), ("description", description)) if value is not None
        }
        if values:
            with transaction() as conn:
                conn.execute(update(project).where(project.c.id == self.project_id).values(**values))

    def _carry_class_styles(self, moves: Mapping[str, str | None]) -> None:
        """Keep each class's layout with it when it is renamed; ``None`` drops it."""
        style = self.info().annotation_style
        classes = style.get("classes") if style else None
        if not isinstance(classes, dict):
            return
        for old, new in moves.items():
            entry = classes.pop(old, None)
            if new is not None and entry is not None:
                classes.setdefault(new, entry)
        self.set_annotation_style(style)

    # ---------------------------------------------------------------- classes
    def _class_task(self) -> int | ScalarSelect[int]:
        """The task whose classes these are: the bound one, else the first, found by the statement itself."""
        if self.scope is not None:
            return self.scope.task_id
        return (
            select(project_task.c.id)
            .where(project_task.c.project_id == self.project_id, project_task.c.archived_at.is_(None))
            .order_by(project_task.c.position, project_task.c.id)
            .limit(1)
            .scalar_subquery()
        )

    def classes(self) -> list[str]:
        """The task's class names in their declared order (YOLO import indexes into this)."""
        with connection() as conn:
            return list(
                conn.execute(
                    select(project_class.c.name)
                    .where(project_class.c.task_id == self._class_task())
                    .order_by(project_class.c.position, project_class.c.id)
                ).scalars()
            )

    def classes_by_task(self) -> dict[int, list[str]]:
        """Every task's classes in their order, archived tasks' too, by task id, in one query."""
        grouped: dict[int, list[str]] = {}
        with connection() as conn:
            rows = conn.execute(
                select(project_class.c.task_id, project_class.c.name)
                .where(project_class.c.project_id == self.project_id)
                .order_by(project_class.c.position, project_class.c.id)
            ).all()
        for task_id, name in rows:
            grouped.setdefault(task_id, []).append(name)
        return grouped

    def class_schemas(self) -> dict[str, ClassSchema]:
        """The bound task's classes with their attribute schemas and skeleton templates."""
        statement = (
            select(
                project_class.c.name,
                project_class.c.attributes,
                project_class.c.skeleton,
                project_class.c.hotkey,
            )
            .where(project_class.c.task_id == self._class_task())
            .order_by(project_class.c.position, project_class.c.id)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
        return {row["name"]: _class_schema_row(row) for row in rows}

    def class_schemas_by_task(self) -> dict[int, dict[str, ClassSchema]]:
        """Every task's class schemas, archived tasks' too, by task id."""
        statement = (
            select(
                project_class.c.task_id,
                project_class.c.name,
                project_class.c.attributes,
                project_class.c.skeleton,
                project_class.c.hotkey,
            )
            .where(project_class.c.project_id == self.project_id)
            .order_by(project_class.c.position, project_class.c.id)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
        grouped: dict[int, dict[str, ClassSchema]] = {}
        for row in rows:
            grouped.setdefault(row["task_id"], {})[row["name"]] = _class_schema_row(row)
        return grouped

    def class_schema(self, name: str) -> ClassSchema:
        """One class's schema; NotFound when the task has no such class."""
        found = self.class_schemas().get(name)
        if found is None:
            raise NotFound("Class not found", class_name=name, classes=self.classes())
        return found

    def set_class_schema(
        self,
        name: str,
        *,
        attributes: Sequence[AttributeDef],
        skeleton: Skeleton | None,
        hotkey: str | None = None,
    ) -> ClassSchema:
        """Replace a class's attribute schema, skeleton template and key."""
        from visiofirm.fields import dump_attribute_schema

        values = {
            "attributes": dump_attribute_schema(attributes),
            "skeleton": dump_skeleton(skeleton),
            "hotkey": hotkey,
        }
        with transaction() as conn:
            result = conn.execute(
                update(project_class)
                .where(
                    project_class.c.project_id == self.project_id,
                    project_class.c.task_id == self._class_task(),
                    project_class.c.name == name,
                )
                .values(**values)
            )
            if result.rowcount == 0:
                raise NotFound("Class not found", class_name=name, classes=self.classes())
        return self.class_schema(name)

    def reconcile_class_attributes(self, name: str, attributes: Sequence[AttributeDef]) -> int:
        """Drop stored attribute values a class's new schema no longer accepts."""
        changed = 0
        task_condition = project_class.c.task_id == self._class_task()
        with connection() as conn:
            task_id = conn.execute(
                select(project_class.c.task_id)
                .where(
                    project_class.c.project_id == self.project_id,
                    project_class.c.name == name,
                    task_condition,
                )
                .limit(1)
            ).scalar_one_or_none()
        if task_id is None:
            return 0
        frame_defs = [defn for defn in attributes if defn.scope != "track"]
        for table in (annotation, set_annotation):
            columns = [table.c.id, table.c.attributes]
            if table is annotation:
                columns.insert(1, table.c.image_id)
            elif table is set_annotation:
                columns.append(table.c.set_id)
            with connection() as conn:
                rows = conn.execute(
                    select(*columns).where(
                        table.c.task_id == task_id,
                        table.c.label == name,
                        table.c.attributes.is_not(None),
                    )
                ).all()
            updates: list[tuple[int, str | None]] = []
            touched: list[int] = []
            for row in rows:
                if table is annotation:
                    row_id, image_id, stored = row
                    set_id = None
                else:
                    row_id, stored, set_id = row
                    image_id = None
                dumped = dump_values(reconcile_values(frame_defs, load_values(stored)))
                if dumped != stored:
                    updates.append((row_id, dumped))
                    if image_id is not None:
                        touched.append(int(image_id))
            if not updates:
                continue
            with transaction() as conn:
                lock_rows(conn, image.c.id, touched)
                for row_id, dumped in updates:
                    conn.execute(update(table).where(table.c.id == row_id).values(attributes=dumped))
                if table is annotation:
                    self._refresh_columns_conn(conn, touched)
                elif touched or updates:
                    # Set objects affect agreement columns; find their images.
                    set_ids = [sid for row in rows if (sid := row[-1]) is not None]
                    if set_ids:
                        from visiofirm.db.tables import annotation_set as _set_table

                        imgs = [
                            int(i)
                            for i in conn.execute(
                                select(_set_table.c.image_id).where(_set_table.c.id.in_(set_ids))
                            ).scalars()
                            if i is not None
                        ]
                        self._refresh_columns_conn(conn, imgs)
            changed += len(updates)
        # Timeline event/segment values carry the class's (frame) attributes too.
        with connection() as conn:
            tl_rows = conn.execute(
                select(timeline_item.c.id, timeline_item.c.video_id, timeline_item.c["values"]).where(
                    timeline_item.c.task_id == task_id,
                    timeline_item.c.label == name,
                    timeline_item.c["values"].is_not(None),
                )
            ).all()
        tl_updates: list[tuple[int, str | None]] = []
        tl_videos: list[int] = []
        for row_id, video_id, stored in tl_rows:
            dumped = dump_values(reconcile_values(frame_defs, load_values(stored)))
            if dumped != stored:
                tl_updates.append((row_id, dumped))
                tl_videos.append(int(video_id))
        if tl_updates:
            with transaction() as conn:
                for row_id, dumped in tl_updates:
                    conn.execute(
                        update(timeline_item).where(timeline_item.c.id == row_id).values(values=dumped)
                    )
                self._refresh_columns_conn(conn, video_ids=tl_videos)
            changed += len(tl_updates)
        track_defs = [defn for defn in attributes if defn.scope == "track"]
        statement = (
            select(video_track.c.id, video_track.c.attributes)
            .join(video, video.c.id == video_track.c.video_id)
            .where(
                video.c.project_id == self.project_id,
                video_track.c.label == name,
                video_track.c.attributes.is_not(None),
            )
        )
        with connection() as conn:
            track_rows = conn.execute(statement).all()
        track_updates = [
            (row_id, dump_values(reconcile_values(track_defs, load_values(stored))))
            for row_id, stored in track_rows
            if dump_values(reconcile_values(track_defs, load_values(stored))) != stored
        ]
        if track_updates:
            with transaction() as conn:
                for row_id, dumped in track_updates:
                    conn.execute(
                        update(video_track).where(video_track.c.id == row_id).values(attributes=dumped)
                    )
            changed += len(track_updates)
        return changed

    def add_classes(self, names: Iterable[str], *, record: bool = True) -> int:
        wanted = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
        if not wanted:
            return 0
        task_id = self.task.task_id
        owned = project_class.c.task_id == task_id
        with transaction() as conn:
            start = conn.execute(
                select(func.coalesce(func.max(project_class.c.position), -1) + 1).where(owned)
            ).scalar_one()
            before = _count(conn, project_class, owned)
            conn.execute(
                insert_ignore(conn, project_class),
                [
                    {
                        "project_id": self.project_id,
                        "task_id": task_id,
                        "name": name,
                        "position": start + offset,
                    }
                    for offset, name in enumerate(wanted)
                ],
            )
            added = _count(conn, project_class, owned) - before
        if added and record:
            self._bump_schema(f"classes added: {', '.join(wanted)}")
        return added

    def _bump_schema(self, note: str) -> None:
        """Record a class change as a new schema version and snapshot."""
        from visiofirm.schema.service import record_change

        record_change(self, note=note)

    # ----------------------------------------------------------------- images
    def add_images(self, entries: Sequence[tuple[str, int, int]]) -> int:
        """Insert ``(path, width, height)`` rows, ignoring ones already present."""
        if not entries:
            return 0
        from visiofirm.storage import stored

        for path, _width, _height in entries:
            stored(path)  # object storage, when a plugin provides one
        owned = image.c.project_id == self.project_id
        with transaction() as conn:
            before = _count(conn, image, owned)
            conn.execute(
                insert_ignore(conn, image),
                [
                    {"project_id": self.project_id, "path": path, "width": width, "height": height}
                    for path, width, height in entries
                ],
            )
            added = _count(conn, image, owned) - before
            if added:
                paths = [path for path, _width, _height in entries]
                ids = list(
                    conn.execute(
                        select(image.c.id).where(
                            image.c.project_id == self.project_id, among(image.c.path, paths)
                        )
                    ).scalars()
                )
                self._refresh_columns_conn(conn, ids)
        if added:
            from visiofirm import events

            events.emit("images.added", project_id=self.project_id, count=added)
        return added

    def images(self) -> list[ImageRecord]:
        with connection() as conn:
            rows = conn.execute(self._images().order_by(image.c.id)).mappings().all()
        return [ImageRecord(r["id"], r["path"], r["width"], r["height"]) for r in rows]

    def image_by_path(self, path: str) -> ImageRecord | None:
        with connection() as conn:
            row = conn.execute(self._images().where(image.c.path == path)).mappings().first()
        return ImageRecord(row["id"], row["path"], row["width"], row["height"]) if row else None

    def image_ids_named(self, filenames: Sequence[str]) -> dict[str, int]:
        """The ids of the images with these filenames; unknown ones are left out."""
        paths = {self.image_path(name): Path(name).name for name in filenames}
        found: dict[str, int] = {}
        listed = list(paths)
        with connection() as conn:
            for start in range(0, len(listed), 500):
                for row in conn.execute(
                    select(image.c.id, image.c.path).where(
                        image.c.project_id == self.project_id, image.c.path.in_(listed[start : start + 500])
                    )
                ):
                    found[paths[row.path]] = row.id
        return found

    def require_image(self, path: str) -> ImageRecord:
        record = self.image_by_path(path)
        if record is None:
            raise NotFound("Image not found in project", project=self.folder, image=Path(path).name)
        return record

    def require_image_by_id(self, image_id: int) -> ImageRecord:
        with connection() as conn:
            row = conn.execute(self._images().where(image.c.id == image_id)).mappings().first()
        if row is None:
            raise NotFound("Image not found in project", image_id=image_id)
        return ImageRecord(row["id"], row["path"], row["width"], row["height"])

    def image_reviewed(self, image_id: int) -> bool:
        """Whether the image's annotation is approved."""
        with connection() as conn:
            value = conn.execute(
                select(image.c.reviewed_at).where(image.c.id == image_id)
            ).scalar_one_or_none()
        return value is not None

    def image_statuses(self) -> list[ImageStatus]:
        """One pass for the grid: annotated / predicted (in the bound task) / reviewed per image."""
        # Counting with a CASE rather than a boolean sum keeps the expression
        # identical on both dialects, and distinguishes "no annotation" from
        # "annotation with NULL confidence": the outer join emits an all-NULL
        # row for unannotated images, so testing confidence alone counts them.
        human = func.count(annotation.c.id).filter(annotation.c.confidence.is_(None))
        predicted = func.count(annotation.c.id).filter(annotation.c.confidence.is_not(None))
        statement = (
            select(
                image.c.id,
                image.c.path,
                image.c.reviewed_at,
                image.c.reviewed_by,
                human.label("human"),
                predicted.label("predicted"),
            )
            .select_from(
                image.outerjoin(
                    annotation, and_(annotation.c.image_id == image.c.id, self.in_scope(annotation))
                )
            )
            .where(image.c.project_id == self.project_id)
            .group_by(image.c.id, image.c.path, image.c.reviewed_at, image.c.reviewed_by)
            .order_by(image.c.id)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
        return [
            ImageStatus(
                image_id=r["id"],
                path=r["path"],
                annotated=bool(r["human"]),
                predicted=bool(r["predicted"]),
                reviewed=r["reviewed_at"] is not None,
                reviewer_id=r["reviewed_by"],
            )
            for r in rows
        ]

    # ------------------------------------------------------- image browser
    # Built for projects of millions of images: every query is bounded, the
    # filters are EXISTS probes on ``ix_annotation_image`` rather than a GROUP
    # BY over the whole join, and pages walk ``ix_image_project_id`` (or the
    # unique ``(project_id, path)`` index when sorted by name) from a cursor.

    def image_path(self, filename: str) -> str:
        """The stored path of one of the project's images, as the import records it.

        Only the name's last component is used, so no filename leaves the folder.
        """
        return str((self.images_dir / Path(filename).name).resolve())

    def _listed_path(self, filename: str) -> str:
        """The stored path behind a name in a listing, where a video's frames are named after its file."""
        folder = self.videos_dir if self.setup_type.is_video else self.images_dir
        return str((folder / Path(filename).name).resolve())

    def _filtered(self, f: ImageFilter) -> list[ColumnElement[bool]]:
        from visiofirm.services import filters

        return filters.conditions(self, f)

    @staticmethod
    def _sort_key(order: ImageOrder) -> ColumnElement[object]:
        return image.c.id if order in ("id", "-id") else image.c.path

    def image_page(
        self,
        f: ImageFilter,
        *,
        order: ImageOrder = "id",
        after: str | None = None,
        offset: int = 0,
        limit: int | None = 100,
    ) -> list[ImageRow]:
        """One page of images in ``order``.

        ``order`` is id, name, either reversed with a leading '-', a custom
        column (``col:<key>`` / ``-col:<key>``), or a sort over updated,
        confidence (min/max), agreement, uncertainty, objects or comments.
        ``after`` is the last row of the previous page's cursor: the next page
        starts right after it, however deep. An ``offset`` is counted from
        there (or from the start).
        """
        from visiofirm.services import filters

        spec = filters.resolve_sort(self, order)
        where = self._filtered(f)
        if after is not None:
            if spec.kind == "id":
                try:
                    prev_id = int(after)
                except (TypeError, ValueError):
                    raise ValidationFailed("Invalid page cursor", after=after) from None
                where.append(image.c.id < prev_id if spec.descending else image.c.id > prev_id)
            elif spec.kind == "name":
                value = self._listed_path(after)
                where.append(image.c.path < value if spec.descending else image.c.path > value)
            else:
                try:
                    payload = json.loads(base64.urlsafe_b64decode(after.encode()).decode())
                    if not isinstance(payload, dict):
                        raise ValueError("cursor is not an object")
                    prev_value = filters.cursor_typed(payload.get("v"), spec.value_type)
                    prev_id = int(payload["id"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise ValidationFailed("Invalid page cursor", after=after) from None
                expr = spec.expression
                if prev_value is None:
                    where.append(and_(expr.is_(None), image.c.id > prev_id))
                else:
                    strict = expr < prev_value if spec.descending else expr > prev_value
                    after_cond = or_(strict, and_(expr == prev_value, image.c.id > prev_id))
                    where.append(or_(expr.is_(None), after_cond))
        # By its name, so that a value worked out per image is worked out once.
        sort = spec.expression.label("__sort")
        by: list[ColumnElement[object]] = [sort.desc() if spec.descending else sort.asc()]
        if isinstance(spec.expression, Column) and spec.kind == "value":
            # NULLS LAST would have SQLite walk the column's index and look up every image that
            # shares a value, such as all those of a new project, where nothing was updated yet.
            by = [spec.expression.is_(None), *by, image.c.id]
        elif spec.kind == "value":  # an id or a name is never missing or shared
            by = [by[0].nulls_last(), image.c.id]
        statement = (
            select(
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
                sort,
            )
            .where(*where)
            .order_by(*by)
            .offset(offset)
            .limit(limit)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
            details = self._page_details(conn, [r["id"] for r in rows])
        out: list[ImageRow] = []
        for r in rows:
            detail = details.get(r["id"], _EMPTY_DETAILS)
            base = filters.cursor_value(r["__sort"], spec.value_type)
            updated = _later(detail.updated_at, r["updated_at"])
            out.append(
                replace(
                    detail,
                    image_id=r["id"],
                    path=r["path"],
                    width=r["width"],
                    height=r["height"],
                    updated_at=updated,
                    reviewed=r["reviewed_at"] is not None,
                    reviewer_id=r["reviewed_by"],
                    agreement=r["agreement"],
                    agreement_ai=r["agreement_ai"],
                    stage=r["stage"],
                    split=r["split"],
                    sort_value=base if spec.kind == "value" else None,
                )
            )
        return out

    def _rows(
        self,
        where: Sequence[ColumnElement[bool]],
        order_by: ColumnElement[object],
        offset: int,
        limit: int | None,
    ) -> list[ImageRow]:
        statement = (
            select(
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
            .where(*where)
            .order_by(order_by)
            .offset(offset)
            .limit(limit)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
            details = self._page_details(conn, [r["id"] for r in rows])
        return [
            replace(
                details.get(r["id"], _EMPTY_DETAILS),
                image_id=r["id"],
                path=r["path"],
                width=r["width"],
                height=r["height"],
                updated_at=_later(details.get(r["id"], _EMPTY_DETAILS).updated_at, r["updated_at"]),
                reviewed=r["reviewed_at"] is not None,
                reviewer_id=r["reviewed_by"],
                agreement=r["agreement"],
                agreement_ai=r["agreement_ai"],
                stage=r["stage"],
                split=r["split"],
            )
            for r in rows
        ]

    def _page_details(self, conn: Connection, ids: Sequence[int]) -> dict[int, ImageRow]:
        """The grid's columns for one page of images, in a few grouped queries.

        Bounded by the page, never by the project: a page is at most a few
        hundred ids, each read through ``ix_annotation_image``.
        """
        if not ids:
            return {}
        human = annotation.c.confidence.is_(None)
        machine = annotation.c.confidence.is_not(None)
        by_model = and_(annotation.c.origin.is_not(None), annotation.c.origin.not_in(("human", "import")))
        totals = (
            conn.execute(
                select(
                    annotation.c.image_id,
                    func.count(annotation.c.id).filter(human).label("objects"),
                    func.count(annotation.c.id).filter(machine).label("predictions"),
                    func.max(annotation.c.confidence).filter(machine).label("max_confidence"),
                    func.min(annotation.c.confidence).filter(machine).label("min_confidence"),
                    func.avg(1 - func.abs(2 * annotation.c.confidence - 1))
                    .filter(machine)
                    .label("uncertainty"),
                    func.min(annotation.c.origin).filter(by_model).label("pre_annotator"),
                    func.max(func.coalesce(annotation.c.updated_at, annotation.c.created_at)).label(
                        "updated_at"
                    ),
                )
                .where(among(annotation.c.image_id, ids), self.in_scope(annotation))
                .group_by(annotation.c.image_id)
            )
            .mappings()
            .all()
        )
        classes: dict[int, list[str]] = {}
        for image_id, label in conn.execute(
            select(annotation.c.image_id, annotation.c.label)
            .where(among(annotation.c.image_id, ids), self.in_scope(annotation))
            .distinct()
            .order_by(annotation.c.image_id, annotation.c.label)
        ):
            classes.setdefault(image_id, []).append(label)
        flags = {
            image_id: open_flags
            for image_id, open_flags in conn.execute(
                select(annotation_flag.c.image_id, func.count())
                .where(among(annotation_flag.c.image_id, ids), annotation_flag.c.resolved_at.is_(None))
                .group_by(annotation_flag.c.image_id)
            )
        }
        details = {
            t["image_id"]: replace(
                _EMPTY_DETAILS,
                annotated=t["objects"] > 0,
                predicted=t["predictions"] > 0,
                objects=t["objects"],
                predictions=t["predictions"],
                max_confidence=_opt_float(t["max_confidence"]),
                min_confidence=_opt_float(t["min_confidence"]),
                uncertainty=_opt_float(t["uncertainty"]),
                pre_annotator=t["pre_annotator"],
                classes=tuple(classes.get(t["image_id"], ())),
                updated_at=t["updated_at"],
            )
            for t in totals
        }
        for image_id, count in flags.items():
            details[image_id] = replace(details.get(image_id, _EMPTY_DETAILS), open_flags=count)
        issue = image_comment.c.kind == "issue"
        for image_id, threads, issues in conn.execute(
            select(image_comment.c.image_id, func.count(), func.count().filter(issue))
            .where(
                among(image_comment.c.image_id, ids),
                image_comment.c.parent_id.is_(None),
                image_comment.c.resolved_at.is_(None),
            )
            .group_by(image_comment.c.image_id)
        ):
            details[image_id] = replace(
                details.get(image_id, _EMPTY_DETAILS), open_comments=threads, open_issue_threads=issues
            )
        # OCR: each image's transcriptions in reading order, joined by newlines.
        texts: dict[int, list[str]] = {}
        for image_id, transcribed in conn.execute(
            select(annotation.c.image_id, annotation.c.text)
            .where(
                among(annotation.c.image_id, ids),
                annotation.c.text.is_not(None),
                self.in_scope(annotation),
            )
            .order_by(
                annotation.c.image_id,
                func.coalesce(annotation.c.reading_order, 2147483647),
                annotation.c.confidence.is_not(None),
                annotation.c.id,
            )
        ):
            if transcribed:
                texts.setdefault(image_id, []).append(str(transcribed))
        for image_id, found in texts.items():
            details[image_id] = replace(details.get(image_id, _EMPTY_DETAILS), text="\n".join(found))
        owners: dict[int, list[SetOwner]] = {}
        for image_id, owner_id, status in conn.execute(
            select(annotation_set.c.image_id, annotation_set.c.owner_id, annotation_set.c.status)
            .where(among(annotation_set.c.image_id, ids))
            .order_by(annotation_set.c.image_id, annotation_set.c.id)
        ):
            owners.setdefault(image_id, []).append(SetOwner(owner_id, status))
        for image_id, found in owners.items():
            details[image_id] = replace(details.get(image_id, _EMPTY_DETAILS), annotators=tuple(found))
        for image_id, held in assignees(conn, self.project_id, ids).items():
            details[image_id] = replace(details.get(image_id, _EMPTY_DETAILS), assignees=tuple(held))
        for image_id, held in claims(conn, ids).items():
            details[image_id] = replace(details.get(image_id, _EMPTY_DETAILS), claims=tuple(held))
        return details

    @staticmethod
    def page_cursor(row: ImageRow, order: ImageOrder) -> str:
        if order not in ("id", "-id", "name", "-name"):
            value = row.sort_value
            if isinstance(value, datetime):
                from visiofirm.db.tables import as_utc

                value = as_utc(value).isoformat()
            payload = json.dumps({"v": value, "id": row.image_id}, separators=(",", ":"), default=str)
            return base64.urlsafe_b64encode(payload.encode()).decode()
        # By name, the file name: the stored path is absolute and must not leave the server.
        return str(row.image_id) if order in ("id", "-id") else Path(row.path).name

    def image_ids(self, f: ImageFilter) -> list[int]:
        """Every matching id, in id order: for sampling, never for listing."""
        with connection() as conn:
            return list(
                conn.execute(select(image.c.id).where(*self._filtered(f)).order_by(image.c.id)).scalars()
            )

    def filenames(self, ids: Collection[int | None]) -> dict[int, str]:
        """The file name of each of these images, by id."""
        with connection() as conn:
            rows = conn.execute(
                select(image.c.id, image.c.path).where(
                    image.c.project_id == self.project_id,
                    among(image.c.id, [i for i in ids if i is not None]),
                )
            ).all()
        return {image_id: os.path.basename(path) for image_id, path in rows}

    def rows_by_id(self, ids: Sequence[int]) -> list[ImageRow]:
        """The rows for these ids, in the order given."""
        if not ids:
            return []
        where = [image.c.project_id == self.project_id, among(image.c.id, ids)]
        rows = {r.image_id: r for r in self._rows(where, image.c.id, 0, len(ids))}
        return [rows[i] for i in ids if i in rows]

    def count_images(self, f: ImageFilter) -> int:
        with connection() as conn:
            return conn.execute(
                select(func.count()).select_from(image).where(*self._filtered(f))
            ).scalar_one()

    @staticmethod
    def _status_condition(status: ImageStatusName) -> ColumnElement[bool]:
        def has(condition: ColumnElement[bool]) -> ColumnElement[bool]:
            return select(annotation.c.id).where(annotation.c.image_id == image.c.id, condition).exists()

        human = annotation.c.confidence.is_(None)
        done = or_(has(human), image.c.reviewed_at.is_not(None))
        if status == "done":
            return done
        if status == "pre_annotated":
            return and_(~done, has(~human))
        return and_(~done, ~has(~human))

    def image_counts(self) -> ImageCounts:
        """How many images fall in each of the browser's buckets, in one pass."""

        def tally(status: ImageStatusName) -> ColumnElement[int]:
            return func.coalesce(func.sum(case((self._status_condition(status), 1), else_=0)), 0)

        statement = select(
            func.count().label("total"),
            tally("done").label("done"),
            tally("pre_annotated").label("pre_annotated"),
        ).where(image.c.project_id == self.project_id)
        with connection() as conn:
            r = conn.execute(statement).mappings().one()
        return ImageCounts(
            r["total"], r["done"], r["pre_annotated"], r["total"] - r["done"] - r["pre_annotated"]
        )

    def image_position(self, f: ImageFilter, order: ImageOrder, filename: str) -> int | None:
        """Where an image falls in the filtered, sorted list; ``None`` when it is not in it."""
        from visiofirm.services import filters

        spec = filters.resolve_sort(self, order)
        where = self._filtered(f)
        with connection() as conn:
            target = conn.execute(
                select(image.c.id, image.c.path).where(*where, image.c.path == self.image_path(filename))
            ).first()
            if target is None:
                return None
            target_id = int(target.id)
            if spec.kind == "id":
                before = image.c.id > target_id if spec.descending else image.c.id < target_id
                return int(
                    conn.execute(select(func.count()).select_from(image).where(*where, before)).scalar_one()
                )
            if spec.kind == "name":
                before = image.c.path > target.path if spec.descending else image.c.path < target.path
                return int(
                    conn.execute(select(func.count()).select_from(image).where(*where, before)).scalar_one()
                )
            raw = conn.execute(select(spec.expression).where(image.c.id == target_id)).scalar_one_or_none()
            if raw is None:
                non_null = conn.execute(
                    select(func.count()).select_from(image).where(*where, spec.expression.is_not(None))
                ).scalar_one()
                null_before = conn.execute(
                    select(func.count())
                    .select_from(image)
                    .where(*where, spec.expression.is_(None), image.c.id < target_id)
                ).scalar_one()
                return int(non_null) + int(null_before)
            typed = filters.cursor_typed(filters.cursor_value(raw, spec.value_type), spec.value_type)
            strict = spec.expression > typed if spec.descending else spec.expression < typed
            before = or_(strict, and_(spec.expression == typed, image.c.id < target_id))
            return int(
                conn.execute(
                    select(func.count())
                    .select_from(image)
                    .where(*where, spec.expression.is_not(None), before)
                ).scalar_one()
            )

    def image_splits(self) -> dict[str, str]:
        """Absolute paths of images assigned a dataset split, mapped to that split."""
        with connection() as conn:
            return {
                str(path): str(split)
                for path, split in conn.execute(
                    select(image.c.path, image.c.split).where(
                        image.c.project_id == self.project_id, image.c.split.is_not(None)
                    )
                )
                if split
            }

    def annotated_images(self) -> list[ImageRecord]:
        """Images carrying at least one human annotation, in stable id order.

        Exporters work from this set: a project's unannotated images are not
        part of a dataset. Ordering is explicit because the old
        ``SELECT DISTINCT`` relied on undefined row order, which made export
        contents vary between runs.
        """
        human = (
            select(annotation.c.id)
            .where(
                annotation.c.image_id == image.c.id,
                annotation.c.confidence.is_(None),
                self.in_scope(annotation),
            )
            .exists()
        )
        with connection() as conn:
            rows = conn.execute(self._images().where(human).order_by(image.c.id)).mappings().all()
        return [ImageRecord(r["id"], r["path"], r["width"], r["height"]) for r in rows]

    def images_by_path(self) -> dict[str, ImageRecord]:
        """Every image keyed by absolute path, for bulk lookups."""
        return {record.path: record for record in self.images()}

    # ------------------------------------------------------------ annotations
    def annotations(self, image_id: int, *, predictions: bool | None = None) -> list[Annotation]:
        """Annotations for an image.

        ``predictions=None`` returns both, ``True`` only model proposals,
        ``False`` only human work.
        """
        statement = select(annotation).where(
            annotation.c.image_id == image_id,
            self._owned(),
            self.in_scope(annotation),
        )
        if predictions is True:
            statement = statement.where(annotation.c.confidence.is_not(None))
        elif predictions is False:
            statement = statement.where(annotation.c.confidence.is_(None))
        with connection() as conn:
            rows = conn.execute(statement.order_by(annotation.c.id)).mappings().all()
        return [Annotation.from_row(row) for row in rows]

    def annotations_by_image(
        self,
        image_ids: Sequence[int] | None = None,
        *,
        predictions: bool | None = False,
    ) -> dict[int, list[Annotation]]:
        """Annotations for many images at once, keyed by image id.

        Exporters walk every image in a project; asking per image turned a
        10 000-image export into 10 000 round trips.
        """
        statement = select(annotation).where(
            annotation.c.image_id.in_(self._owned_image_ids())
            if image_ids is None
            else among(annotation.c.image_id, image_ids),
            self.in_scope(annotation),
        )
        if predictions is True:
            statement = statement.where(annotation.c.confidence.is_not(None))
        elif predictions is False:
            statement = statement.where(annotation.c.confidence.is_(None))
        with connection() as conn:
            rows = conn.execute(statement.order_by(annotation.c.image_id, annotation.c.id)).mappings()
            grouped: dict[int, list[Annotation]] = {}
            for row in rows:
                grouped.setdefault(row["image_id"], []).append(Annotation.from_row(row))
        return grouped

    def object_counts(self, image_ids: Sequence[int]) -> dict[int, int]:
        """How many objects each image's final annotation holds, in every task; predictions are not counted."""
        statement = (
            select(annotation.c.image_id, func.count())
            .where(
                annotation.c.image_id.in_(image_ids),
                annotation.c.confidence.is_(None),
                self._of_active_tasks(annotation),
            )
            .group_by(annotation.c.image_id)
        )
        with connection() as conn:
            found = {image_id: count for image_id, count in conn.execute(statement)}
        return {image_id: found.get(image_id, 0) for image_id in image_ids}

    def is_reviewed(self, image_id: int) -> bool:
        """Whether one image has been accepted, without scanning the project."""
        with connection() as conn:
            reviewed = conn.execute(
                select(image.c.reviewed_at).where(
                    image.c.id == image_id, image.c.project_id == self.project_id
                )
            ).scalar_one_or_none()
        return reviewed is not None

    # -------------------------------------------------------------- depth
    def depth_record(self, image_id: int) -> DepthRecord | None:
        """What is stored about one image's depth estimate, if anything."""
        with connection() as conn:
            row = conn.execute(select(depth_map).where(depth_map.c.image_id == image_id)).mappings().first()
        return _depth(row) if row else None

    def save_depth(
        self,
        image_id: int,
        *,
        path: str,
        model: str,
        min_depth: float,
        max_depth: float,
        width: int,
        height: int,
        fx: float | None = None,
        fy: float | None = None,
        cx: float | None = None,
        cy: float | None = None,
    ) -> DepthRecord:
        """Record a depth estimate, replacing any earlier one for the image."""
        values = {
            "image_id": image_id,
            "path": path,
            "model": model,
            "min_depth": min_depth,
            "max_depth": max_depth,
            "width": width,
            "height": height,
            "fx": fx,
            "fy": fy,
            "cx": cx,
            "cy": cy,
        }
        with transaction() as conn:
            conn.execute(delete(depth_map).where(depth_map.c.image_id == image_id))
            conn.execute(insert(depth_map).values(**values))
        return DepthRecord(
            image_id=image_id,
            path=path,
            model=model,
            min_depth=min_depth,
            max_depth=max_depth,
            width=width,
            height=height,
            fx=fx,
            fy=fy,
            cx=cx,
            cy=cy,
        )

    def images_without_depth(self) -> list[ImageRecord]:
        """Images the depth pass has not reached yet, in stable id order."""
        estimated = select(depth_map.c.image_id)
        with connection() as conn:
            rows = (
                conn.execute(self._images().where(image.c.id.not_in(estimated)).order_by(image.c.id))
                .mappings()
                .all()
            )
        return [ImageRecord(r["id"], r["path"], r["width"], r["height"]) for r in rows]

    def replace_annotations(
        self,
        image_id: int,
        annotations: Sequence[Annotation],
        *,
        user_id: int | None,
        mark_reviewed: bool = True,
        keep_predictions: bool = False,
        origin: str | None = None,
        run_id: str | None = None,
    ) -> int:
        """Replace everything on an image with what the annotator just drew.

        Clearing predictions as well is deliberate: accepting a frame means the
        proposals have been adjudicated. With ``keep_predictions`` -- a draft
        saved while the annotator is still working -- items that carry a
        confidence are written back as proposals instead, so saving one edited
        box does not accept every other proposal on the image.
        """
        # Deduplicate by content, but keep each survivor's own provenance.
        origins: dict[Annotation, tuple[str | None, str | None]] = {}
        for a in self._filed(annotations):
            origins.setdefault(_identity(a), (a.origin, a.run_id))
        unique = list(origins)
        with transaction() as conn:
            lock_rows(conn, image.c.id, [image_id])
            owned = conn.execute(
                select(image.c.id).where(image.c.id == image_id, image.c.project_id == self.project_id)
            ).first()
            if owned is None:
                raise NotFound("Image not found in project", image_id=image_id)
            conn.execute(
                delete(annotation).where(annotation.c.image_id == image_id, self.in_scope(annotation))
            )
            if unique:
                conn.execute(
                    insert(annotation),
                    [
                        {
                            "image_id": image_id,
                            "user_id": None if proposal else user_id,
                            "kind": str(a.kind),
                            "label": a.label,
                            "confidence": a.confidence if proposal else None,
                            "origin": (origins[a][0] or "model") if proposal else (origin or "human"),
                            **_geometry(a),
                            "run_id": origins[a][1] if origins[a][1] is not None else run_id,
                        }
                        for a in unique
                        for proposal in [keep_predictions and a.confidence is not None]
                    ],
                )
            if keep_predictions and run_id is not None:
                # An import's own predictions, beside the person's work it brings.
                self._keep_run_predictions_conn(
                    conn,
                    image_id,
                    [
                        {"kind": str(a.kind), "label": a.label, "confidence": a.confidence, **_geometry(a)}
                        | {"run_id": run_id}
                        for a in unique
                        if a.confidence is not None and origins[a][1] is None
                    ],
                )
            if mark_reviewed:
                conn.execute(
                    update(image)
                    .where(image.c.id == image_id)
                    .values(reviewed_at=_now(), reviewed_by=user_id, updated_at=_now())
                )
            else:
                self._touch_conn(conn, [image_id])
            self._refresh_columns_conn(conn, [image_id])
        return len(unique)

    def add_predictions(
        self,
        image_id: int,
        annotations: Sequence[Annotation],
        *,
        origin: str | None = None,
        run_id: str | None = None,
    ) -> int:
        """Append model proposals, leaving human annotations untouched."""
        rows = [
            {
                "image_id": image_id,
                "kind": str(a.kind),
                "label": a.label,
                "confidence": a.confidence or 0.0,
                "origin": a.origin or origin or "model",
                **_geometry(a),
                "run_id": a.run_id or run_id,
            }
            for a in self._filed(annotations)
        ]
        if not rows:
            return 0
        with transaction() as conn:
            lock_rows(conn, image.c.id, [image_id])
            self._record_run_writes_conn(conn, image_id, rows)
            conn.execute(insert(annotation), rows)
            self._touch_conn(conn, [image_id])
            self._refresh_columns_conn(conn, [image_id])
        return len(rows)

    def _record_run_writes_conn(
        self, conn: Connection, image_id: int, rows: Sequence[Mapping[str, object]]
    ) -> None:
        """Keep a copy of what a prediction run just wrote, and count it: classes, predictions and images."""
        by_run: dict[str, list[Mapping[str, object]]] = {}
        for row in rows:
            rid = row.get("run_id")
            if isinstance(rid, str) and rid:
                by_run.setdefault(rid, []).append(row)
        lock_rows(conn, prediction_run.c.id, by_run)
        for rid, written in by_run.items():
            run = (
                conn.execute(
                    select(prediction_run).where(
                        prediction_run.c.id == rid, prediction_run.c.project_id == self.project_id
                    )
                )
                .mappings()
                .first()
            )
            if run is None:
                continue
            had = conn.execute(
                select(run_prediction.c.id)
                .where(run_prediction.c.image_id == image_id, run_prediction.c.run_id == rid)
                .limit(1)
            ).first()
            self._keep_run_predictions_conn(conn, image_id, written)
            try:
                by_class = json.loads(run["by_class"] or "{}")
                if not isinstance(by_class, dict):
                    by_class = {}
            except (TypeError, json.JSONDecodeError):
                by_class = {}
            for row in written:
                label = str(row["label"])
                by_class[label] = int(by_class.get(label, 0)) + 1
            conn.execute(
                update(prediction_run)
                .where(prediction_run.c.id == rid)
                .values(
                    image_count=int(run["image_count"]) + (0 if had is not None else 1),
                    prediction_count=int(run["prediction_count"]) + len(written),
                    by_class=json.dumps(dict(sorted(by_class.items())), sort_keys=True),
                )
            )

    def _keep_run_predictions_conn(
        self, conn: Connection, image_id: int, rows: Iterable[Mapping[str, object]]
    ) -> None:
        """Copy predictions as their run wrote them, out of reach of what people do with them."""
        columns = [c.name for c in run_prediction.columns if c.name not in ("id", "image_id")]
        kept = [{"image_id": image_id, **{name: row[name] for name in columns}} for row in rows]
        if kept:
            conn.execute(insert(run_prediction), kept)

    def _annotation_scope(
        self,
        *,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        labels: Sequence[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
    ) -> list[ColumnElement[bool]]:
        """This project's annotation rows, narrowed by whichever filters are set."""
        few = image_ids is not None or annotation_ids is not None
        owned = self._owned() if few else annotation.c.image_id.in_(self._owned_image_ids())
        conditions = [owned, self.in_scope(annotation)]
        if image_ids is not None:
            conditions.append(among(annotation.c.image_id, image_ids))
        if annotation_ids is not None:
            conditions.append(among(annotation.c.id, annotation_ids))
        if labels is not None:
            conditions.append(annotation.c.label.in_(list(labels)))
        if origin is not None:
            conditions.append(annotation.c.origin.like(origin.replace("*", "%")))
        if run_id is not None:
            conditions.append(annotation.c.run_id == run_id)
        return conditions

    def _prediction_scope(
        self,
        *,
        min_confidence: float = 0.0,
        video_id: int | None = None,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        origin: str | None = None,
        labels: Sequence[str] | None = None,
        run_id: str | None = None,
    ) -> list[ColumnElement[bool]]:
        conditions = [
            annotation.c.confidence.is_not(None),
            annotation.c.confidence >= min_confidence,
            *self._annotation_scope(
                image_ids=image_ids,
                annotation_ids=annotation_ids,
                labels=labels,
                origin=origin,
                run_id=run_id,
            ),
        ]
        if video_id is not None:
            conditions.append(
                annotation.c.image_id.in_(select(frame.c.image_id).where(frame.c.video_id == video_id))
            )
        return conditions

    def _heads(self, conditions: Sequence[ColumnElement[bool]]) -> list[AnnotationHead]:
        statement = select(
            annotation.c.id,
            annotation.c.image_id,
            annotation.c.task_id,
            annotation.c.track_id,
            annotation.c.label,
            annotation.c.confidence,
            annotation.c.origin,
            annotation.c.attributes,
        )
        with connection() as conn:
            rows = conn.execute(statement.where(*conditions).order_by(annotation.c.id))
            return [AnnotationHead(*row) for row in rows]

    def predictions_matching(self, **scope: object) -> list[AnnotationHead]:
        """The proposals an accept or discard with the same scope would touch."""
        return self._heads(self._prediction_scope(**scope))

    def predicted_images(self, **scope: object) -> list[int]:
        """The images with a proposal an accept or discard with the same scope would touch."""
        statement = select(annotation.c.image_id).where(*self._prediction_scope(**scope)).distinct()
        with connection() as conn:
            return list(conn.execute(statement).scalars())

    def accept_predictions(
        self,
        *,
        user_id: int | None,
        min_confidence: float = 0.0,
        video_id: int | None = None,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        origin: str | None = None,
        labels: Sequence[str] | None = None,
        run_id: str | None = None,
    ) -> int:
        """Promote model proposals to human annotations ("blind trust").

        The proposal's ``origin`` is kept, so an accepted agent proposal still
        says it came from the agent; ``user_id`` records who accepted it.
        """
        conditions = self._prediction_scope(
            min_confidence=min_confidence,
            video_id=video_id,
            image_ids=image_ids,
            annotation_ids=annotation_ids,
            origin=origin,
            labels=labels,
            run_id=run_id,
        )
        with transaction() as conn:
            touched = list(
                conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars()
            )
            lock_rows(conn, image.c.id, touched)
            result = conn.execute(
                update(annotation)
                .where(*conditions)
                .values(confidence=None, user_id=user_id, updated_at=_now())
            )
            self._touch_conn(conn, touched)
            self._refresh_columns_conn(conn, touched)
            return result.rowcount

    def discard_predictions(self, **scope: object) -> int:
        """Delete pending proposals a person turned down. What their runs wrote stays on record."""
        with transaction() as conn:
            conditions = self._prediction_scope(**scope)
            touched = list(
                conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars()
            )
            lock_rows(conn, image.c.id, touched)
            count = conn.execute(delete(annotation).where(*conditions)).rowcount
            self._touch_conn(conn, touched)
            self._refresh_columns_conn(conn, touched)
            return count

    def replace_predictions(self, image_id: int) -> int:
        """Clear an image's pending proposals for a new run, as if their runs had never written there."""
        from visiofirm.services.runs import adjust_run_counts_conn

        with transaction() as conn:
            conditions = self._prediction_scope(image_ids=[image_id])
            replaced = conn.execute(
                select(annotation.c.run_id).where(*conditions, annotation.c.run_id.is_not(None)).distinct()
            ).scalars()
            for run_id in replaced.all():
                kept = (
                    run_prediction.c.run_id == run_id,
                    run_prediction.c.image_id == image_id,
                    self.in_scope(run_prediction),
                )
                labels = conn.execute(
                    select(run_prediction.c.label, func.count()).where(*kept).group_by(run_prediction.c.label)
                ).all()
                conn.execute(delete(run_prediction).where(*kept))
                elsewhere = conn.execute(
                    select(run_prediction.c.id)
                    .where(run_prediction.c.run_id == run_id, run_prediction.c.image_id == image_id)
                    .limit(1)
                ).first()
                adjust_run_counts_conn(
                    conn,
                    self.project_id,
                    run_id,
                    labels={label: -count for label, count in labels},
                    image_delta=-1 if elsewhere is None else 0,
                )
            count = conn.execute(delete(annotation).where(*conditions)).rowcount
            self._touch_conn(conn, [image_id])
            self._refresh_columns_conn(conn, [image_id])
            return count

    # ------------------------------------------------------- annotation sets
    def annotations_matching(
        self,
        *,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        labels: Sequence[str] | None = None,
        origin: str | None = None,
        run_id: str | None = None,
        kind: str = "all",
    ) -> list[AnnotationHead]:
        """Annotations, predictions or both, narrowed by any of the filters.

        ``kind`` is ``predictions`` (model proposals), ``annotations`` (accepted
        ones) or ``all``.
        """
        conditions = self._annotation_scope(
            image_ids=image_ids,
            annotation_ids=annotation_ids,
            labels=labels,
            origin=origin,
            run_id=run_id,
        )
        if kind == "predictions":
            conditions.append(annotation.c.confidence.is_not(None))
        elif kind == "annotations":
            conditions.append(annotation.c.confidence.is_(None))
        elif kind != "all":
            raise ValidationFailed("kind is predictions, annotations or all", kind=kind)
        return self._heads(conditions)

    def delete_annotation_ids(self, annotation_ids: Sequence[int]) -> int:
        if not annotation_ids:
            return 0
        with transaction() as conn:
            conditions = (
                among(annotation.c.id, annotation_ids),
                self._owned(),
            )
            touched = list(
                conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars()
            )
            lock_rows(conn, image.c.id, touched)
            count = conn.execute(delete(annotation).where(*conditions)).rowcount
            self._touch_conn(conn, touched)
            self._refresh_columns_conn(conn, touched)
            return count

    def relabel_annotation_ids(
        self,
        annotation_ids: Sequence[int],
        label: str,
        *,
        attributes: Mapping[int, str | None] | None = None,
    ) -> int:
        if not annotation_ids:
            return 0
        owned = self._owned()
        with transaction() as conn:
            touched = list(
                conn.execute(
                    select(annotation.c.image_id)
                    .where(among(annotation.c.id, annotation_ids), owned)
                    .distinct()
                ).scalars()
            )
            lock_rows(conn, image.c.id, touched)
            count = conn.execute(
                update(annotation)
                .where(among(annotation.c.id, annotation_ids), owned)
                .values(label=label, updated_at=_now())
            ).rowcount
            if attributes:
                groups: dict[str | None, list[int]] = {}
                for annotation_id, value in attributes.items():
                    groups.setdefault(value, []).append(annotation_id)
                for value, ids in groups.items():
                    conn.execute(
                        update(annotation).where(among(annotation.c.id, ids), owned).values(attributes=value)
                    )
            self._touch_conn(conn, touched)
            self._refresh_columns_conn(conn, touched)
            return count

    # ----------------------------------------------------- single annotations
    def annotation_by_id(self, annotation_id: int) -> Annotation:
        with connection() as conn:
            row = (
                conn.execute(select(annotation).where(annotation.c.id == annotation_id, self._owned()))
                .mappings()
                .first()
            )
        if row is None or (self.scope is not None and row["task_id"] != self.scope.task_id):
            raise NotFound("Annotation not found", annotation_id=annotation_id)
        return Annotation.from_row(row)

    def update_annotation(
        self, annotation_id: int, updated: Annotation, *, user_id: int | None
    ) -> Annotation:
        """Replace one annotation's label and geometry in place, keeping its id."""
        current = self.annotation_by_id(annotation_id)
        (updated,) = self._filed([replace(updated, task_id=updated.task_id or current.task_id)])
        values = {
            "label": updated.label,
            "kind": str(updated.kind),
            **_geometry(updated),
            "updated_at": _now(),
        }
        if updated.confidence is not None or current.confidence is not None:
            values["confidence"] = updated.confidence
        if not current.is_prediction:
            values["user_id"] = user_id
        if updated.origin:
            values["origin"] = updated.origin
        with transaction() as conn:
            lock_rows(conn, image.c.id, [current.image_id])
            conn.execute(update(annotation).where(annotation.c.id == annotation_id).values(**values))
            self._touch_conn(conn, [current.image_id])
            self._refresh_columns_conn(conn, [current.image_id])
        return self.annotation_by_id(annotation_id)

    def delete_annotation(self, annotation_id: int) -> Annotation:
        current = self.annotation_by_id(annotation_id)
        with transaction() as conn:
            lock_rows(conn, image.c.id, [current.image_id])
            conn.execute(delete(annotation).where(annotation.c.id == annotation_id))
            self._touch_conn(conn, [current.image_id])
            self._refresh_columns_conn(conn, [current.image_id])
        return current

    def image_rows(self, image_id: int) -> list[dict[str, object]]:
        """Every annotation row of an image, as plain values (for snapshots)."""
        with connection() as conn:
            rows = (
                conn.execute(
                    select(annotation)
                    .where(annotation.c.image_id == image_id, self._owned())
                    .order_by(annotation.c.id)
                )
                .mappings()
                .all()
            )
        return [
            {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items() if k != "image_id"}
            for row in rows
        ]

    def restore_image_rows(self, image_id: int, rows: Sequence[dict[str, object]]) -> int:
        """Put an image back to exactly the rows of an earlier snapshot."""
        self.require_image_by_id(image_id)
        columns = {c.name for c in annotation.columns} - {"id", "image_id", "created_at", "updated_at"}
        # A snapshot taken before tasks existed names none: its rows go under the first.
        home = self.task.task_id
        with transaction() as conn:
            lock_rows(conn, image.c.id, [image_id])
            self._restore_run_predictions_conn(conn, image_id, rows)
            conn.execute(delete(annotation).where(annotation.c.image_id == image_id))
            if rows:
                conn.execute(
                    insert(annotation),
                    [
                        {
                            "image_id": image_id,
                            **{k: r.get(k) for k in columns},
                            "task_id": r.get("task_id") or home,
                        }
                        for r in rows
                    ],
                )
            self._touch_conn(conn, [image_id])
            self._refresh_columns_conn(conn, [image_id])
        return len(rows)

    def _restore_run_predictions_conn(
        self, conn: Connection, image_id: int, rows: Sequence[Mapping[str, object]]
    ) -> None:
        """Forget the runs whose proposals an undo takes back, and put back those it brings back."""
        pending = {
            run_id
            for run_id in conn.execute(
                select(annotation.c.run_id)
                .where(
                    annotation.c.image_id == image_id,
                    annotation.c.confidence.is_not(None),
                    annotation.c.run_id.is_not(None),
                )
                .distinct()
            ).scalars()
        }
        back = [row for row in rows if row.get("run_id") and row.get("confidence") is not None]
        undone = pending - {row["run_id"] for row in back}
        if undone:
            conn.execute(
                delete(run_prediction).where(
                    run_prediction.c.image_id == image_id, run_prediction.c.run_id.in_(undone)
                )
            )
        if back:
            on_record = set(
                conn.execute(
                    select(run_prediction.c.run_id).where(run_prediction.c.image_id == image_id).distinct()
                ).scalars()
            )
            known = set(
                conn.execute(
                    select(prediction_run.c.id).where(prediction_run.c.project_id == self.project_id)
                ).scalars()
            )
            self._keep_run_predictions_conn(
                conn, image_id, (row for row in back if row["run_id"] in known - on_record)
            )

    # --------------------------------------------------------------- OCR text
    def search_text(self, query: str, *, limit: int = 200) -> list[TextRow]:
        """Annotations and predictions of active tasks whose transcription contains ``query``."""
        needle = f"%{_like_literal(query)}%"
        statement = (
            select(
                image.c.path,
                image.c.id,
                annotation.c.id,
                annotation.c.text,
                annotation.c.label,
                annotation.c.reading_order,
                annotation.c.confidence,
                annotation.c.origin,
                annotation.c.task_id,
            )
            .join(image, image.c.id == annotation.c.image_id)
            .where(
                image.c.project_id == self.project_id,
                self.in_scope(annotation),
                annotation.c.text.is_not(None),
                func.lower(annotation.c.text).like(needle.lower(), escape="\\"),
            )
            .order_by(image.c.id, annotation.c.id)
            .limit(limit)
        )
        with connection() as conn:
            rows = conn.execute(statement).all()
        return [
            TextRow(
                image_path=str(path),
                image_id=int(image_id),
                annotation_id=int(annotation_id),
                text=str(text),
                label=str(label),
                reading_order=reading_order,
                confidence=confidence,
                origin=origin,
                task_id=task_id,
            )
            for path, image_id, annotation_id, text, label, reading_order, confidence, origin, task_id in rows
        ]

    def count_text(self, query: str) -> int:
        """How many annotations and predictions contain ``query``, ignoring ``search_text``'s limit."""
        needle = f"%{_like_literal(query)}%"
        statement = (
            select(func.count(annotation.c.id))
            .join(image, image.c.id == annotation.c.image_id)
            .where(
                image.c.project_id == self.project_id,
                self.in_scope(annotation),
                annotation.c.text.is_not(None),
                func.lower(annotation.c.text).like(needle.lower(), escape="\\"),
            )
        )
        with connection() as conn:
            return int(conn.execute(statement).scalar_one())

    def set_reading_order(self, image_id: int, annotation_ids: Sequence[int]) -> int:
        """Number ``annotation_ids`` 1..n on one image; returns how many rows changed."""
        with connection() as conn:
            owned = conn.execute(
                select(image.c.id).where(image.c.id == image_id, image.c.project_id == self.project_id)
            ).first()
        if owned is None:
            raise NotFound("Image not found in project", image_id=image_id)
        changed = 0
        with transaction() as conn:
            lock_rows(conn, image.c.id, [image_id])
            for position, annotation_id in enumerate(annotation_ids, start=1):
                result = conn.execute(
                    update(annotation)
                    .where(
                        annotation.c.id == annotation_id,
                        annotation.c.image_id == image_id,
                        self.in_scope(annotation),
                    )
                    .values(reading_order=position, updated_at=_now())
                )
                changed += result.rowcount
            if changed:
                self._touch_conn(conn, [image_id])
        return changed

    def set_reviewed(self, image_id: int, user_id: int | None, reviewed: bool = True) -> None:
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id == image_id, image.c.project_id == self.project_id)
                .values(
                    reviewed_at=_now() if reviewed else None,
                    reviewed_by=user_id if reviewed else None,
                    updated_at=_now(),
                )
            )

    # -------------------------------------------------------- annotation sets
    # Each person's own pass over an image, beside its final set (``annotation``).

    def _sets(self) -> Select:
        objects = (
            select(func.count(set_annotation.c.id))
            .where(set_annotation.c.set_id == annotation_set.c.id)
            .scalar_subquery()
        )
        return (
            select(
                annotation_set,
                (users.c.first_name + literal(" ") + users.c.last_name).label("owner_name"),
                objects.label("objects"),
            )
            .join(image, image.c.id == annotation_set.c.image_id)
            .join(users, users.c.id == annotation_set.c.owner_id)
            .where(image.c.project_id == self.project_id)
        )

    @staticmethod
    def _set_record(row: RowMapping) -> AnnotationSetRecord:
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

    def annotation_sets(self, image_id: int) -> list[AnnotationSetRecord]:
        """Every person's set on an image, oldest first."""
        statement = self._sets().where(annotation_set.c.image_id == image_id).order_by(annotation_set.c.id)
        with connection() as conn:
            return [self._set_record(r) for r in conn.execute(statement).mappings()]

    def annotation_set(self, set_id: int) -> AnnotationSetRecord:
        with connection() as conn:
            row = conn.execute(self._sets().where(annotation_set.c.id == set_id)).mappings().first()
        if row is None:
            raise NotFound("Annotation set not found", set_id=set_id)
        return self._set_record(row)

    def annotation_sets_by_id(self, set_ids: Sequence[int]) -> list[AnnotationSetRecord]:
        statement = self._sets().where(annotation_set.c.id.in_(set_ids)).order_by(annotation_set.c.id)
        with connection() as conn:
            return [self._set_record(r) for r in conn.execute(statement).mappings()]

    def create_annotation_set(
        self, image_id: int, owner_id: int, annotations: Sequence[Annotation]
    ) -> AnnotationSetRecord:
        """Start one person's set on an image, empty or from what they were handed."""
        self.require_image_by_id(image_id)
        try:
            with transaction() as conn:
                set_id = conn.execute(
                    insert(annotation_set).values(image_id=image_id, owner_id=owner_id, status="draft")
                ).inserted_primary_key[0]
                self._insert_set_objects(conn, set_id, self._filed(annotations))
        except IntegrityError:
            raise Conflict("You already have an annotation of this image", image_id=image_id) from None
        return self.annotation_set(set_id)

    @staticmethod
    def _insert_set_objects(conn: Connection, set_id: int, annotations: Sequence[Annotation]) -> None:
        # Filed under their tasks already. A set holds what a person stands
        # behind: a prediction they kept loses its confidence and keeps its provenance.
        origins: dict[Annotation, str | None] = {}
        for a in annotations:
            origins.setdefault(replace(_identity(a), confidence=None), a.origin)
        if origins:
            conn.execute(
                insert(set_annotation),
                [
                    {
                        "set_id": set_id,
                        "kind": str(a.kind),
                        "label": a.label,
                        "origin": origin or "human",
                        **{k: v for k, v in _geometry(a).items() if k not in ("track_id", "run_id")},
                    }
                    for a, origin in origins.items()
                ],
            )

    def replace_set_annotations(
        self, set_id: int, annotations: Sequence[Annotation], *, status: SetStatus
    ) -> AnnotationSetRecord:
        """Replace a set's objects and set its status in one step."""
        record = self.annotation_set(set_id)
        now = _now()
        with transaction() as conn:
            conn.execute(
                delete(set_annotation).where(set_annotation.c.set_id == set_id, self.in_scope(set_annotation))
            )
            self._insert_set_objects(conn, set_id, self._filed(annotations))
            submitted = (
                record.submitted_at if status == "submitted" and record.status == "submitted" else None
            )
            conn.execute(
                update(annotation_set)
                .where(annotation_set.c.id == set_id)
                .values(
                    status=status,
                    updated_at=now,
                    submitted_at=(submitted or now) if status == "submitted" else None,
                )
            )
            self._refresh_columns_conn(conn, [record.image_id])
        return self.annotation_set(set_id)

    def delete_annotation_set(self, set_id: int) -> None:
        record = self.annotation_set(set_id)
        with transaction() as conn:
            conn.execute(delete(annotation_set).where(annotation_set.c.id == set_id))
            conn.execute(
                delete(item_response).where(
                    item_response.c.image_id == record.image_id, item_response.c.set_id == set_id
                )
            )
            self._refresh_columns_conn(conn, [record.image_id])

    def _set_objects(self) -> Select:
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
            .where(image.c.project_id == self.project_id, self.in_scope(set_annotation))
        )

    def set_annotations(self, set_id: int) -> list[Annotation]:
        statement = self._set_objects().where(set_annotation.c.set_id == set_id).order_by(set_annotation.c.id)
        with connection() as conn:
            return [Annotation.from_row(r) for r in conn.execute(statement).mappings()]

    def sets_annotations(self, image_id: int) -> dict[int, list[Annotation]]:
        """Every set's objects on an image, keyed by set id."""
        statement = (
            self._set_objects()
            .add_columns(set_annotation.c.set_id.label("of_set"))
            .where(annotation_set.c.image_id == image_id)
            .order_by(set_annotation.c.id)
        )
        grouped: dict[int, list[Annotation]] = {}
        with connection() as conn:
            for row in conn.execute(statement).mappings():
                grouped.setdefault(row["of_set"], []).append(Annotation.from_row(row))
        return grouped

    def set_agreement(self, image_id: int, agreement: float | None, agreement_ai: float | None) -> None:
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id == image_id, image.c.project_id == self.project_id)
                .values(agreement=agreement, agreement_ai=agreement_ai, updated_at=_now())
            )

    # ------------------------------------------------------------ class edits
    def _class_rows(self, table: Table) -> ColumnElement[bool]:
        """The rows of ``table`` the class task's class edits apply to: a task is one project's alone."""
        return table.c.task_id == self._class_task()

    def class_usage(self, name: str) -> dict[str, int]:
        owned = self._class_rows(annotation)
        with connection() as conn:
            human = _count(
                conn, annotation, owned, annotation.c.label == name, annotation.c.confidence.is_(None)
            )
            predicted = _count(
                conn, annotation, owned, annotation.c.label == name, annotation.c.confidence.is_not(None)
            )
            # Objects in people's own sets and timeline labels count as
            # annotations: deleting the class removes them too.
            human += _count(
                conn,
                set_annotation,
                self._class_rows(set_annotation),
                set_annotation.c.label == name,
            )
            human += _count(
                conn,
                timeline_item,
                self._class_rows(timeline_item),
                timeline_item.c.label == name,
            )
        return {"annotations": human, "predictions": predicted}

    def rename_class(self, old: str, new: str) -> int:
        """Rename a class and every annotation carrying it. Returns rows relabelled."""
        new = new.strip()
        if not new:
            raise ValidationFailed("A class needs a name")
        classes = self.classes()
        if old not in classes:
            raise NotFound("Class not found", name=old)
        if new in classes:
            raise ValidationFailed("That class already exists; merge instead", name=new)
        owned = self._class_rows(annotation)
        with transaction() as conn:
            images = [
                int(i)
                for i in conn.execute(
                    select(annotation.c.image_id).where(owned, annotation.c.label == old)
                ).scalars()
                if i is not None
            ]
            images += [
                int(i)
                for i in conn.execute(
                    select(annotation_set.c.image_id)
                    .join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
                    .where(self._class_rows(set_annotation), set_annotation.c.label == old)
                ).scalars()
                if i is not None
            ]
            vids = [
                int(v)
                for v in conn.execute(
                    select(timeline_item.c.video_id).where(
                        self._class_rows(timeline_item), timeline_item.c.label == old
                    )
                ).scalars()
            ]
            lock_rows(conn, image.c.id, images)
            conn.execute(
                update(project_class)
                .where(self._class_rows(project_class), project_class.c.name == old)
                .values(name=new)
            )
            changed = conn.execute(
                update(annotation).where(owned, annotation.c.label == old).values(label=new)
            ).rowcount
            changed += conn.execute(
                update(set_annotation)
                .where(self._class_rows(set_annotation), set_annotation.c.label == old)
                .values(label=new)
            ).rowcount
            changed += conn.execute(
                update(timeline_item)
                .where(self._class_rows(timeline_item), timeline_item.c.label == old)
                .values(label=new)
            ).rowcount
            conn.execute(
                update(run_prediction)
                .where(self._class_rows(run_prediction), run_prediction.c.label == old)
                .values(label=new)
            )
            conn.execute(
                update(video_track)
                .where(
                    video_track.c.video_id.in_(
                        select(video.c.id).where(video.c.project_id == self.project_id)
                    ),
                    video_track.c.label == old,
                )
                .values(label=new)
            )
            self._refresh_columns_conn(conn, images, video_ids=vids)
        self._carry_class_styles({old: new})
        self._bump_schema(f"class renamed: {old} -> {new}")
        return changed

    def class_holders(self, names: Sequence[str]) -> tuple[list[int], list[int]]:
        """The images whose final annotation uses one of these classes, and the annotation sets that do."""
        with connection() as conn:
            images = conn.execute(
                select(annotation.c.image_id)
                .where(
                    self._class_rows(annotation),
                    annotation.c.label.in_(names),
                    annotation.c.confidence.is_(None),
                )
                .distinct()
            ).scalars()
            sets = conn.execute(
                select(set_annotation.c.set_id)
                .where(self._class_rows(set_annotation), set_annotation.c.label.in_(names))
                .distinct()
            ).scalars()
            return list(images), list(sets)

    def merge_classes(self, sources: Sequence[str], target: str) -> int:
        """Fold ``sources`` into ``target`` (created if missing). Returns rows relabelled."""
        sources = [s for s in dict.fromkeys(sources) if s != target]
        missing = [s for s in sources if s not in self.classes()]
        if missing:
            raise NotFound("Class not found", names=missing)
        if not sources:
            return 0
        self.add_classes([target], record=False)
        owned = self._class_rows(annotation)
        with transaction() as conn:
            images = [
                int(i)
                for i in conn.execute(
                    select(annotation.c.image_id).where(owned, annotation.c.label.in_(sources))
                ).scalars()
                if i is not None
            ]
            images += [
                int(i)
                for i in conn.execute(
                    select(annotation_set.c.image_id)
                    .join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
                    .where(self._class_rows(set_annotation), set_annotation.c.label.in_(sources))
                ).scalars()
                if i is not None
            ]
            vids = [
                int(v)
                for v in conn.execute(
                    select(timeline_item.c.video_id).where(
                        self._class_rows(timeline_item), timeline_item.c.label.in_(sources)
                    )
                ).scalars()
            ]
            lock_rows(conn, image.c.id, images)
            moved = conn.execute(
                update(annotation).where(owned, annotation.c.label.in_(sources)).values(label=target)
            ).rowcount
            moved += conn.execute(
                update(set_annotation)
                .where(self._class_rows(set_annotation), set_annotation.c.label.in_(sources))
                .values(label=target)
            ).rowcount
            moved += conn.execute(
                update(timeline_item)
                .where(self._class_rows(timeline_item), timeline_item.c.label.in_(sources))
                .values(label=target)
            ).rowcount
            conn.execute(
                update(run_prediction)
                .where(self._class_rows(run_prediction), run_prediction.c.label.in_(sources))
                .values(label=target)
            )
            conn.execute(
                update(video_track)
                .where(
                    video_track.c.video_id.in_(
                        select(video.c.id).where(video.c.project_id == self.project_id)
                    ),
                    video_track.c.label.in_(sources),
                )
                .values(label=target)
            )
            conn.execute(
                delete(project_class).where(
                    self._class_rows(project_class), project_class.c.name.in_(sources)
                )
            )
            self._refresh_columns_conn(conn, images, video_ids=vids)
        self._carry_class_styles(dict.fromkeys(sources))
        self._bump_schema(f"classes merged into {target}: {', '.join(sources)}")
        return moved

    def delete_class(self, name: str, *, delete_annotations: bool = False) -> int:
        """Remove a class; refuses while annotations use it unless told to delete them."""
        if name not in self.classes():
            raise NotFound("Class not found", name=name)
        usage = self.class_usage(name)
        owned = self._class_rows(annotation)
        if (usage["annotations"] or usage["predictions"]) and not delete_annotations:
            raise ValidationFailed("Class is still in use", name=name, **usage)
        with transaction() as conn:
            images, vids = self._affected_task_items_conn(conn, self.task.task_id)
            lock_rows(conn, image.c.id, images)
            removed = conn.execute(delete(annotation).where(owned, annotation.c.label == name)).rowcount
            removed += conn.execute(
                delete(set_annotation).where(self._class_rows(set_annotation), set_annotation.c.label == name)
            ).rowcount
            removed += conn.execute(
                delete(timeline_item).where(self._class_rows(timeline_item), timeline_item.c.label == name)
            ).rowcount
            conn.execute(
                delete(run_prediction).where(self._class_rows(run_prediction), run_prediction.c.label == name)
            )
            conn.execute(
                delete(video_track).where(
                    video_track.c.video_id.in_(
                        select(video.c.id).where(video.c.project_id == self.project_id)
                    ),
                    video_track.c.label == name,
                )
            )
            conn.execute(
                delete(project_class).where(self._class_rows(project_class), project_class.c.name == name)
            )
            self._refresh_columns_conn(conn, images, video_ids=vids)
        self._carry_class_styles({name: None})
        self._bump_schema(f"class deleted: {name}")
        return removed

    def reorder_classes(self, names: Sequence[str]) -> list[str]:
        """Put the classes in this order, which numbers them in a YOLO export."""
        current = self.classes()
        if len(names) != len(current) or set(names) != set(current):
            raise ValidationFailed("List every class exactly once", classes=current)
        with transaction() as conn:
            for position, name in enumerate(names):
                conn.execute(
                    update(project_class)
                    .where(self._class_rows(project_class), project_class.c.name == name)
                    .values(position=position)
                )
        if list(names) != current:
            self._bump_schema("classes reordered")
        return self.classes()

    # ------------------------------------------------------------- image query
    def query_images(
        self,
        *,
        annotated: bool | None = None,
        predicted: bool | None = None,
        reviewed: bool | None = None,
        has_class: str | None = None,
        min_confidence: float | None = None,
        max_confidence: float | None = None,
        min_boxes: int | None = None,
        max_boxes: int | None = None,
        flagged: bool | None = None,
        origin: str | None = None,
    ) -> list[ImageStatus]:
        """Images matching every filter given, in id order."""
        wanted = set(
            self.image_ids(
                ImageFilter(
                    annotated=annotated,
                    predicted=predicted,
                    reviewed=reviewed,
                    has_class=has_class,
                    min_confidence=min_confidence,
                    max_confidence=max_confidence,
                    min_boxes=min_boxes,
                    max_boxes=max_boxes,
                    flagged=flagged,
                    origin=origin,
                )
            )
        )
        return [s for s in self.image_statuses() if s.image_id in wanted]

    # ------------------------------------------------------------ the guide
    def labeling_guide(self) -> str:
        with connection() as conn:
            return (
                conn.execute(
                    select(project.c.labeling_guide).where(project.c.id == self.project_id)
                ).scalar_one_or_none()
                or ""
            )

    def set_labeling_guide(self, text: str, user_id: int | None) -> int:
        """Replace the guide, as a new version; returns its number."""
        newest = select(func.coalesce(func.max(guide_version.c.version), 0)).where(
            guide_version.c.project_id == self.project_id
        )
        try:
            with transaction() as conn:
                version = int(conn.execute(newest).scalar_one()) + 1
                conn.execute(
                    insert(guide_version).values(
                        project_id=self.project_id, version=version, body=text, created_by=user_id
                    )
                )
                conn.execute(
                    update(project).where(project.c.id == self.project_id).values(labeling_guide=text)
                )
        except IntegrityError:
            raise Conflict("Someone else just changed the guide; reload it", project=self.folder) from None
        return version

    def _deletion_scope(
        self,
        conn: Connection,
        image_id: int | None,
        video_id: int | None,
        frame_range: tuple[int, int] | None,
        user_id: int | None,
        predictions: bool | None,
    ) -> tuple[list[int] | None, list[ColumnElement[bool]]]:
        """The images in scope (None: all of them) and the annotation rows to remove."""
        image_ids = self._resolve_image_ids(conn, image_id, video_id, frame_range)
        conditions = [
            among(annotation.c.image_id, image_ids)
            if image_ids is not None
            else annotation.c.image_id.in_(self._owned_image_ids()),
            self.in_scope(annotation),
        ]
        if user_id is not None:
            conditions.append(annotation.c.user_id == user_id)
        if predictions is True:
            conditions.append(annotation.c.confidence.is_not(None))
        elif predictions is False:
            conditions.append(annotation.c.confidence.is_(None))
        return image_ids, conditions

    def count_deletable(
        self,
        *,
        image_id: int | None = None,
        video_id: int | None = None,
        frame_range: tuple[int, int] | None = None,
        user_id: int | None = None,
        predictions: bool | None = None,
    ) -> int:
        """How many rows :meth:`delete_annotations` with the same scope would remove."""
        with connection() as conn:
            _, conditions = self._deletion_scope(conn, image_id, video_id, frame_range, user_id, predictions)
            return _count(conn, annotation, *conditions)

    def deletable_images(
        self,
        *,
        image_id: int | None = None,
        video_id: int | None = None,
        frame_range: tuple[int, int] | None = None,
        user_id: int | None = None,
    ) -> list[int]:
        """The images :meth:`delete_annotations` with the same scope would take an accepted object from."""
        with connection() as conn:
            _, conditions = self._deletion_scope(conn, image_id, video_id, frame_range, user_id, False)
            return list(conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars())

    def delete_annotations(
        self,
        *,
        image_id: int | None = None,
        video_id: int | None = None,
        frame_range: tuple[int, int] | None = None,
        user_id: int | None = None,
        predictions: bool | None = None,
        labels: Collection[str] | None = None,
        unmark_reviewed: bool = True,
    ) -> int:
        """Delete annotations by any combination of scope filters."""
        with transaction() as conn:
            image_ids, conditions = self._deletion_scope(
                conn, image_id, video_id, frame_range, user_id, predictions
            )
            if labels is not None:
                conditions.append(annotation.c.label.in_(labels))
            touched = list(
                conn.execute(select(annotation.c.image_id).where(*conditions).distinct()).scalars()
            )
            scope = conn.execute(self._owned_image_ids()).scalars().all() if image_ids is None else image_ids
            lock_rows(conn, image.c.id, scope)
            deleted = conn.execute(delete(annotation).where(*conditions)).rowcount
            if unmark_reviewed and predictions is not True:
                target = (
                    among(image.c.id, image_ids)
                    if image_ids is not None
                    else image.c.project_id == self.project_id
                )
                conn.execute(update(image).where(target).values(reviewed_at=None, reviewed_by=None))
            self._refresh_columns_conn(conn, touched)
            return deleted

    def _resolve_image_ids(
        self,
        conn: Connection,
        image_id: int | None,
        video_id: int | None,
        frame_range: tuple[int, int] | None,
    ) -> list[int] | None:
        """``None`` means "every image in the project"; a list means exactly those."""
        if image_id is not None:
            return [image_id]
        if video_id is None:
            return None
        statement = (
            select(frame.c.image_id)
            .join(video, video.c.id == frame.c.video_id)
            .where(frame.c.video_id == video_id, video.c.project_id == self.project_id)
        )
        if frame_range is not None:
            start, end = frame_range
            if start > end:
                raise ValidationFailed("frame range start exceeds end", start=start, end=end)
            statement = statement.where(frame.c.frame_number.between(start, end))
        return list(conn.execute(statement).scalars())

    # ----------------------------------------------------------------- videos
    def add_video(self, record: VideoRecord) -> int:
        with transaction() as conn:
            conn.execute(
                insert_ignore(conn, video),
                [
                    {
                        "project_id": self.project_id,
                        "path": record.path,
                        "name": record.name,
                        "duration": record.duration,
                        "fps": record.fps,
                        "frame_count": record.frame_count,
                        "width": record.width,
                        "height": record.height,
                    }
                ],
            )
            video_id = int(
                conn.execute(
                    select(video.c.id).where(
                        video.c.project_id == self.project_id, video.c.path == record.path
                    )
                ).scalar_one()
            )
            from visiofirm.services.columns import materialise_items_conn

            materialise_items_conn(conn, self, "video", [video_id])
            return video_id

    def videos(self) -> list[VideoRecord]:
        with connection() as conn:
            rows = (
                conn.execute(select(video).where(video.c.project_id == self.project_id).order_by(video.c.id))
                .mappings()
                .all()
            )
        return [_video(r) for r in rows]

    def require_video(self, video_id: int) -> VideoRecord:
        with connection() as conn:
            row = (
                conn.execute(
                    select(video).where(video.c.id == video_id, video.c.project_id == self.project_id)
                )
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound("Video not found", video_id=video_id)
        return _video(row)

    def register_frames(self, video_id: int, *, target_fps: float = 5.0) -> int:
        """Create the image and frame rows for every frame of a video.

        Frames are addressed by the virtual path ``<video>#<n>`` so they reuse
        the images table rather than being extracted to disk.
        """
        record = self.require_video(video_id)
        if record.frame_count <= 0:
            return 0
        step = max(1, round(record.fps / target_fps)) if 0 < target_fps < record.fps else 1
        paths = [f"{record.path}#{n}" for n in range(record.frame_count)]
        with transaction() as conn:
            conn.execute(
                insert_ignore(conn, image),
                [
                    {
                        "project_id": self.project_id,
                        "path": path,
                        "width": record.width,
                        "height": record.height,
                    }
                    for path in paths
                ],
            )
            ids = {
                r["path"]: r["id"]
                for r in conn.execute(
                    select(image.c.id, image.c.path).where(
                        image.c.project_id == self.project_id, among(image.c.path, paths)
                    )
                ).mappings()
            }
            owned = frame.c.video_id == video_id
            before = _count(conn, frame, owned)
            conn.execute(
                insert_ignore(conn, frame),
                [
                    {
                        "video_id": video_id,
                        "image_id": ids[paths[n]],
                        "frame_number": n,
                        "subsampled": n % step == 0,
                        "timestamp": record.timestamp_of(n),
                    }
                    for n in range(record.frame_count)
                    if paths[n] in ids
                ],
            )
            return _count(conn, frame, owned) - before

    def frames(self, video_id: int) -> list[FrameRecord]:
        with connection() as conn:
            rows = (
                conn.execute(select(frame).where(frame.c.video_id == video_id).order_by(frame.c.frame_number))
                .mappings()
                .all()
            )
        return [_frame(r) for r in rows]

    def frame_image_id(self, video_id: int, frame_number: int) -> int:
        """Image id for one frame, creating the rows if the frame is new."""
        record = self.require_video(video_id)
        path = f"{record.path}#{frame_number}"
        with transaction() as conn:
            conn.execute(
                insert_ignore(conn, image),
                [
                    {
                        "project_id": self.project_id,
                        "path": path,
                        "width": record.width,
                        "height": record.height,
                    }
                ],
            )
            image_id = conn.execute(
                select(image.c.id).where(image.c.project_id == self.project_id, image.c.path == path)
            ).scalar_one()
            conn.execute(
                insert_ignore(conn, frame),
                [
                    {
                        "video_id": video_id,
                        "image_id": image_id,
                        "frame_number": frame_number,
                        "timestamp": record.timestamp_of(frame_number),
                        "subsampled": False,
                    }
                ],
            )
            return image_id

    def video_id_of_image(self, image_id: int) -> int | None:
        """The video whose frame this image row is, or None for a plain image."""
        with connection() as conn:
            return conn.execute(
                select(frame.c.video_id)
                .join(video, video.c.id == frame.c.video_id)
                .where(frame.c.image_id == image_id, video.c.project_id == self.project_id)
            ).scalar_one_or_none()

    def video_annotations(self, video_id: int) -> dict[int, list[Annotation]]:
        """Every annotation of a video, keyed by frame number."""
        statement = (
            select(frame.c.frame_number, annotation)
            .select_from(frame.join(annotation, annotation.c.image_id == frame.c.image_id))
            .where(frame.c.video_id == video_id)
            .order_by(frame.c.frame_number, annotation.c.id)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
        grouped: dict[int, list[Annotation]] = {}
        for row in rows:
            grouped.setdefault(row["frame_number"], []).append(Annotation.from_row(row))
        return grouped

    def annotated_frames(self, video_id: int) -> list[FrameRecord]:
        """Frames of a video that carry human annotations."""
        human = (
            select(annotation.c.id)
            .where(annotation.c.image_id == frame.c.image_id, annotation.c.confidence.is_(None))
            .exists()
        )
        with connection() as conn:
            rows = (
                conn.execute(
                    select(frame).where(frame.c.video_id == video_id, human).order_by(frame.c.frame_number)
                )
                .mappings()
                .all()
            )
        return [_frame(r) for r in rows]

    def videos_with_annotations(self) -> list[VideoRecord]:
        """Videos having at least one annotated frame."""
        human = (
            select(frame.c.id)
            .select_from(frame.join(annotation, annotation.c.image_id == frame.c.image_id))
            .where(frame.c.video_id == video.c.id, annotation.c.confidence.is_(None))
            .exists()
        )
        with connection() as conn:
            rows = (
                conn.execute(
                    select(video).where(video.c.project_id == self.project_id, human).order_by(video.c.id)
                )
                .mappings()
                .all()
            )
        return [_video(r) for r in rows]

    # ------------------------------------------------------------- tracks
    def tracks(self, video_id: int) -> list[VideoTrack]:
        """A video's tracks, oldest first."""
        self.require_video(video_id)
        with connection() as conn:
            rows = (
                conn.execute(
                    select(video_track).where(video_track.c.video_id == video_id).order_by(video_track.c.id)
                )
                .mappings()
                .all()
            )
        return [_video_track(r) for r in rows]

    def track(self, track_id: int) -> VideoTrack:
        """One track of this project's videos."""
        with connection() as conn:
            row = (
                conn.execute(
                    select(video_track)
                    .join(video, video.c.id == video_track.c.video_id)
                    .where(video_track.c.id == track_id, video.c.project_id == self.project_id)
                )
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound("Track not found", track_id=track_id)
        return _video_track(row)

    def create_track(
        self, video_id: int, label: str, *, attributes: str | None = None, created_by: int | None = None
    ) -> VideoTrack:
        self.require_video(video_id)
        with transaction() as conn:
            track_id = conn.execute(
                insert(video_track).values(
                    video_id=video_id, label=label, attributes=attributes, created_by=created_by
                )
            ).inserted_primary_key[0]
        return self.track(track_id)

    def update_track(
        self,
        track_id: int,
        *,
        label: str | None = None,
        attributes: str | None = None,
        change_attributes: bool = False,
    ) -> VideoTrack:
        self.track(track_id)
        values: dict[str, object] = {}
        if label is not None:
            values["label"] = label
        if change_attributes:
            values["attributes"] = attributes
        if values:
            owned = self._owned()
            with transaction() as conn:
                conn.execute(update(video_track).where(video_track.c.id == track_id).values(**values))
                if label is not None:
                    touched = list(
                        conn.execute(
                            select(annotation.c.image_id)
                            .where(annotation.c.track_id == track_id, owned)
                            .distinct()
                        ).scalars()
                    )
                    lock_rows(conn, image.c.id, touched)
                    conn.execute(
                        update(annotation).where(annotation.c.track_id == track_id, owned).values(label=label)
                    )
                    self._refresh_columns_conn(conn, touched)
        return self.track(track_id)

    def merge_tracks(self, source_id: int, target_id: int) -> int:
        """Move every annotation of ``source_id`` onto ``target_id`` and delete the source.

        Per-track values the target does not set are carried over from the source.
        """
        source = self.track(source_id)
        target = self.track(target_id)
        merged = {**load_values(source.attributes), **load_values(target.attributes)}
        owned = self._owned()
        with transaction() as conn:
            frames = select(annotation.c.image_id).where(annotation.c.track_id == source_id, owned)
            lock_rows(conn, image.c.id, conn.execute(frames).scalars().all())
            moved = conn.execute(
                update(annotation).where(annotation.c.track_id == source_id, owned).values(track_id=target_id)
            ).rowcount
            if merged != load_values(target.attributes):
                conn.execute(
                    update(video_track)
                    .where(video_track.c.id == target_id)
                    .values(attributes=dump_values(merged))
                )
            conn.execute(delete(video_track).where(video_track.c.id == source_id))
        return moved

    def track_frame_rows(self, track_id: int) -> list[TrackFrameRow]:
        """Every annotation of a track with its frame number, in frame order."""
        self.track(track_id)
        statement = (
            select(
                annotation.c.id,
                frame.c.frame_number,
                annotation.c.confidence,
                annotation.c.attributes,
            )
            .select_from(annotation.join(frame, frame.c.image_id == annotation.c.image_id))
            .where(annotation.c.track_id == track_id)
            .order_by(frame.c.frame_number, annotation.c.id)
        )
        with connection() as conn:
            rows = conn.execute(statement).all()
        return [
            TrackFrameRow(
                annotation_id=row[0],
                frame_number=row[1],
                is_prediction=row[2] is not None,
                attributes=row[3],
            )
            for row in rows
        ]

    def set_annotation_track(self, annotation_ids: Sequence[int], track_id: int | None) -> int:
        if not annotation_ids:
            return 0
        chosen = among(annotation.c.id, annotation_ids)
        with transaction() as conn:
            frames = select(annotation.c.image_id).where(chosen)
            lock_rows(conn, image.c.id, conn.execute(frames).scalars().all())
            return conn.execute(update(annotation).where(chosen).values(track_id=track_id)).rowcount

    def update_annotation_attributes(self, updates: Sequence[tuple[int, str | None]]) -> int:
        """Set or clear stored attribute JSON on annotation rows."""
        if not updates:
            return 0
        with transaction() as conn:
            ids = [annotation_id for annotation_id, _attributes in updates]
            touched = list(
                conn.execute(
                    select(annotation.c.image_id).where(among(annotation.c.id, ids), self._owned()).distinct()
                ).scalars()
            )
            lock_rows(conn, image.c.id, touched)
            for annotation_id, attributes in updates:
                conn.execute(
                    update(annotation)
                    .where(annotation.c.id == annotation_id)
                    .values(attributes=attributes, updated_at=_now())
                )
            self._touch_conn(conn, touched)
            self._refresh_columns_conn(conn, touched)
        return len(updates)

    # ------------------------------------------------------------- statistics
    def totals(self) -> ProjectTotals:
        """How far along the project is, in one query: what a list of projects shows of each."""
        human = (
            select(annotation.c.id)
            .where(annotation.c.image_id == image.c.id, annotation.c.confidence.is_(None))
            .exists()
        )
        with connection() as conn:
            row = conn.execute(
                select(func.count(), func.count().filter(human), func.count(image.c.reviewed_at)).where(
                    image.c.project_id == self.project_id
                )
            ).one()
        return ProjectTotals(*row)

    def statistics(self) -> ProjectStatistics:
        owned = self._owned_image_ids()
        human = annotation.c.confidence.is_(None)
        totals = self.totals()
        with connection() as conn:
            distribution = {
                r["label"]: r["n"]
                for r in conn.execute(
                    select(annotation.c.label, func.count().label("n"))
                    .where(human, annotation.c.image_id.in_(owned))
                    .group_by(annotation.c.label)
                    .order_by(func.count().desc(), annotation.c.label)
                ).mappings()
            }
            per_image = list(
                conn.execute(
                    select(func.count(annotation.c.id))
                    .select_from(
                        image.outerjoin(
                            annotation,
                            (annotation.c.image_id == image.c.id) & human,
                        )
                    )
                    .where(image.c.project_id == self.project_id)
                    .group_by(image.c.id)
                    .order_by(image.c.id)
                ).scalars()
            )
        return ProjectStatistics(totals.images, totals.annotated, totals.reviewed, distribution, per_image)


def _depth(row: RowMapping) -> DepthRecord:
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


def _video_track(row: RowMapping) -> VideoTrack:
    created = row["created_at"]
    return VideoTrack(
        track_id=row["id"],
        video_id=row["video_id"],
        label=row["label"],
        attributes=row["attributes"],
        created_by=row["created_by"],
        created_at=created.isoformat() if isinstance(created, datetime) else str(created or ""),
    )


def _video(row: RowMapping) -> VideoRecord:
    return VideoRecord(
        row["id"],
        row["path"],
        row["name"],
        row["duration"],
        row["fps"],
        row["frame_count"],
        row["width"],
        row["height"],
    )


def _frame(row: RowMapping) -> FrameRecord:
    return FrameRecord(
        row["id"],
        row["video_id"],
        row["image_id"],
        row["frame_number"],
        bool(row["subsampled"]),
        row["timestamp"],
    )
