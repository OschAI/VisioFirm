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

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import Connection, Table, and_, case, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Select
from sqlalchemy.sql.dml import Insert

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import (
    _now,
    agent_session,
    annotation,
    annotation_flag,
    depth_map,
    frame,
    image,
    project,
    project_class,
    video,
)
from visiofirm.domain import (
    Annotation,
    FrameRecord,
    ImageRecord,
    SetupType,
    VideoRecord,
)
from visiofirm.errors import NotFound, ValidationFailed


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
    status: ImageStatusName | None = None


ImageOrder = Literal["id", "-id", "name", "-name"]


@dataclass(frozen=True, slots=True)
class ImageRow:
    """One image as the browser lists it: geometry plus status."""

    image_id: int
    path: str
    width: int
    height: int
    annotated: bool
    predicted: bool
    reviewed: bool
    reviewer_id: int | None


@dataclass(frozen=True, slots=True)
class ImageCounts:
    total: int
    done: int
    pre_annotated: int
    unannotated: int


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


def insert_ignore(conn: Connection, table: Table) -> Insert:
    """An INSERT that skips rows violating a unique constraint.

    ``INSERT OR IGNORE`` and ``ON CONFLICT DO NOTHING`` mean the same thing but
    are spelled per dialect, and SQLAlchemy only exposes the clause on the
    dialect-specific insert construct.
    """
    name = conn.dialect.name
    if name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    elif name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:  # pragma: no cover - no third dialect is supported
        raise ValidationFailed("Unsupported database backend", dialect=name)
    return dialect_insert(table).on_conflict_do_nothing()


def _count(conn: Connection, table: Table, *conditions: ColumnElement[bool]) -> int:
    return conn.execute(select(func.count()).select_from(table).where(*conditions)).scalar_one()


def _geometry(item: Annotation) -> dict[str, float | str | None]:
    """The geometry columns for one annotation: box, polygon or mask, 3D box, or none."""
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
    }


def _identity(item: Annotation) -> Annotation:
    """Strip row identity so two annotations compare by content alone."""
    return replace(item, annotation_id=None, image_id=None, user_id=None, origin=None)


def _like_literal(text: str) -> str:
    """``text`` matched literally inside a LIKE pattern escaped with a backslash."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _isoformat(value: datetime | str | None) -> str:
    """Timestamps reach the API as strings; the drivers return datetimes."""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value or "")


class ProjectRepository:
    """Every read and write for a single project."""

    def __init__(self, project_id: int, root: str | Path) -> None:
        self.project_id = project_id
        self.root = Path(root)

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
                )
            )
            project_id = result.inserted_primary_key[0]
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
        """Remove the project row; cascades take the rest of its data."""
        with transaction() as conn:
            # A conversation is its user's, not the project's: one that deletes the
            # project it was about must still be there to report it.
            conn.execute(
                update(agent_session)
                .where(agent_session.c.project_id == self.project_id)
                .values(project_id=None)
            )
            conn.execute(delete(project).where(project.c.id == self.project_id))

    # ------------------------------------------------------------ scoping
    def _images(self) -> Select:
        return select(image).where(image.c.project_id == self.project_id)

    def _owned_image_ids(self) -> Select:
        return select(image.c.id).where(image.c.project_id == self.project_id)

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

    @property
    def setup_type(self) -> SetupType:
        return self.info().setup_type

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
    def classes(self) -> list[str]:
        """Class names in their declared order (YOLO import indexes into this)."""
        with connection() as conn:
            return list(
                conn.execute(
                    select(project_class.c.name)
                    .where(project_class.c.project_id == self.project_id)
                    .order_by(project_class.c.position, project_class.c.id)
                ).scalars()
            )

    def add_classes(self, names: Iterable[str]) -> int:
        wanted = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
        if not wanted:
            return 0
        owned = project_class.c.project_id == self.project_id
        with transaction() as conn:
            start = conn.execute(
                select(func.coalesce(func.max(project_class.c.position), -1) + 1).where(owned)
            ).scalar_one()
            before = _count(conn, project_class, owned)
            conn.execute(
                insert_ignore(conn, project_class),
                [
                    {"project_id": self.project_id, "name": name, "position": start + offset}
                    for offset, name in enumerate(wanted)
                ],
            )
            return _count(conn, project_class, owned) - before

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

    def require_image(self, path: str) -> ImageRecord:
        record = self.image_by_path(path)
        if record is None:
            raise NotFound("Image not found in project", path=path)
        return record

    def require_image_by_id(self, image_id: int) -> ImageRecord:
        with connection() as conn:
            row = conn.execute(self._images().where(image.c.id == image_id)).mappings().first()
        if row is None:
            raise NotFound("Image not found in project", image_id=image_id)
        return ImageRecord(row["id"], row["path"], row["width"], row["height"])

    def image_statuses(self) -> list[ImageStatus]:
        """One pass for the grid: annotated / predicted / reviewed per image."""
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
            .select_from(image.outerjoin(annotation, annotation.c.image_id == image.c.id))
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

    def _filtered(self, f: ImageFilter) -> list[ColumnElement[bool]]:
        def has(*conditions: ColumnElement[bool]) -> ColumnElement[bool]:
            return select(annotation.c.id).where(annotation.c.image_id == image.c.id, *conditions).exists()

        def boxes() -> ColumnElement[int]:
            return (
                select(func.count(annotation.c.id))
                .where(annotation.c.image_id == image.c.id)
                .scalar_subquery()
            )

        human = annotation.c.confidence.is_(None)
        machine = annotation.c.confidence.is_not(None)
        where: list[ColumnElement[bool]] = [image.c.project_id == self.project_id]
        if f.annotated is not None:
            where.append(has(human) if f.annotated else ~has(human))
        if f.predicted is not None:
            where.append(has(machine) if f.predicted else ~has(machine))
        if f.reviewed is not None:
            where.append(image.c.reviewed_at.is_not(None) if f.reviewed else image.c.reviewed_at.is_(None))
        if f.has_class is not None:
            where.append(has(annotation.c.label == f.has_class))
        if f.min_confidence is not None or f.max_confidence is not None:
            bounds = [machine]
            if f.min_confidence is not None:
                bounds.append(annotation.c.confidence >= f.min_confidence)
            if f.max_confidence is not None:
                bounds.append(annotation.c.confidence <= f.max_confidence)
            where.append(has(*bounds))
        if f.min_boxes is not None:
            where.append(boxes() >= f.min_boxes)
        if f.max_boxes is not None:
            where.append(boxes() <= f.max_boxes)
        if f.origin is not None:
            where.append(has(annotation.c.origin.like(f.origin.replace("*", "%"))))
        if f.flagged is not None:
            open_flag = (
                select(annotation_flag.c.id)
                .where(annotation_flag.c.image_id == image.c.id, annotation_flag.c.resolved_at.is_(None))
                .exists()
            )
            where.append(open_flag if f.flagged else ~open_flag)
        if f.status is not None:
            where.append(self._status_condition(f.status))
        if f.search:
            # Matched against the filename only: every path shares the
            # project's directory, which would otherwise match too.
            filename = func.substr(image.c.path, len(str(self.images_dir.resolve())) + 2)
            where.append(filename.like(f"%{_like_literal(f.search)}%", escape="\\"))
        return where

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

        ``after`` is the last row of the previous page (its id, or its file
        name when sorted by name): the next page starts right after it through
        the index, however deep. An
        ``offset`` is counted from there (or from the start), for a jump to
        an arbitrary position.
        """
        key = self._sort_key(order)
        descending = order.startswith("-")
        where = self._filtered(f)
        if after is not None:
            value: object = int(after) if key is image.c.id else self.image_path(after)
            where.append(key < value if descending else key > value)
        return self._rows(where, key.desc() if descending else key.asc(), offset, limit)

    def _rows(
        self,
        where: Sequence[ColumnElement[bool]],
        order_by: ColumnElement[object],
        offset: int,
        limit: int | None,
    ) -> list[ImageRow]:
        human = annotation.c.confidence.is_(None)

        def has(condition: ColumnElement[bool]) -> ColumnElement[bool]:
            return select(annotation.c.id).where(annotation.c.image_id == image.c.id, condition).exists()

        statement = (
            select(
                image.c.id,
                image.c.path,
                image.c.width,
                image.c.height,
                image.c.reviewed_at,
                image.c.reviewed_by,
                has(human).label("human"),
                has(~human).label("machine"),
            )
            .where(*where)
            .order_by(order_by)
            .offset(offset)
            .limit(limit)
        )
        with connection() as conn:
            rows = conn.execute(statement).mappings().all()
        return [
            ImageRow(
                image_id=r["id"],
                path=r["path"],
                width=r["width"],
                height=r["height"],
                annotated=bool(r["human"]),
                predicted=bool(r["machine"]),
                reviewed=r["reviewed_at"] is not None,
                reviewer_id=r["reviewed_by"],
            )
            for r in rows
        ]

    @staticmethod
    def page_cursor(row: ImageRow, order: ImageOrder) -> str:
        # By name, the file name: the stored path is absolute and must not leave the server.
        return str(row.image_id) if order in ("id", "-id") else Path(row.path).name

    def image_ids(self, f: ImageFilter) -> list[int]:
        """Every matching id, in id order: for sampling, never for listing."""
        with connection() as conn:
            return list(
                conn.execute(select(image.c.id).where(*self._filtered(f)).order_by(image.c.id)).scalars()
            )

    def rows_by_id(self, ids: Sequence[int]) -> list[ImageRow]:
        """The rows for these ids, in the order given."""
        if not ids:
            return []
        where = [image.c.project_id == self.project_id, image.c.id.in_(ids)]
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
        where = self._filtered(f)
        with connection() as conn:
            target = conn.execute(
                select(image.c.id, image.c.path).where(*where, image.c.path == self.image_path(filename))
            ).first()
            if target is None:
                return None
            key = self._sort_key(order)
            value = target.id if key is image.c.id else target.path
            before = key > value if order.startswith("-") else key < value
            return conn.execute(select(func.count()).select_from(image).where(*where, before)).scalar_one()

    def delete_image(self, image_id: int) -> bool:
        with transaction() as conn:
            result = conn.execute(
                delete(image).where(image.c.id == image_id, image.c.project_id == self.project_id)
            )
            return result.rowcount > 0

    def annotated_images(self) -> list[ImageRecord]:
        """Images carrying at least one human annotation, in stable id order.

        Exporters work from this set: a project's unannotated images are not
        part of a dataset. Ordering is explicit because the old
        ``SELECT DISTINCT`` relied on undefined row order, which made export
        contents vary between runs.
        """
        human = (
            select(annotation.c.id)
            .where(annotation.c.image_id == image.c.id, annotation.c.confidence.is_(None))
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
            annotation.c.image_id.in_(self._owned_image_ids()),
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
            annotation.c.image_id.in_(self._owned_image_ids() if image_ids is None else image_ids)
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
    ) -> int:
        """Replace everything on an image with what the annotator just drew.

        Clearing predictions as well is deliberate: accepting a frame means the
        proposals have been adjudicated. With ``keep_predictions`` -- a draft
        saved while the annotator is still working -- items that carry a
        confidence are written back as proposals instead, so saving one edited
        box does not accept every other proposal on the image.
        """
        # Deduplicate by content, but keep each survivor's own provenance.
        origins: dict[Annotation, str | None] = {}
        for a in annotations:
            origins.setdefault(_identity(a), a.origin)
        unique = list(origins)
        with transaction() as conn:
            owned = conn.execute(
                select(image.c.id).where(image.c.id == image_id, image.c.project_id == self.project_id)
            ).first()
            if owned is None:
                raise NotFound("Image not found in project", image_id=image_id)
            conn.execute(delete(annotation).where(annotation.c.image_id == image_id))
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
                            "origin": (origins[a] or "model") if proposal else (origin or "human"),
                            **_geometry(a),
                        }
                        for a in unique
                        for proposal in [keep_predictions and a.confidence is not None]
                    ],
                )
            if mark_reviewed:
                conn.execute(
                    update(image)
                    .where(image.c.id == image_id)
                    .values(reviewed_at=_now(), reviewed_by=user_id)
                )
        return len(unique)

    def add_predictions(
        self, image_id: int, annotations: Sequence[Annotation], *, origin: str | None = None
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
            }
            for a in annotations
        ]
        if not rows:
            return 0
        with transaction() as conn:
            conn.execute(insert(annotation), rows)
        return len(rows)

    def _annotation_scope(
        self,
        *,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        labels: Sequence[str] | None = None,
        origin: str | None = None,
    ) -> list[ColumnElement[bool]]:
        """This project's annotation rows, narrowed by whichever filters are set."""
        conditions = [annotation.c.image_id.in_(self._owned_image_ids())]
        if image_ids is not None:
            conditions.append(annotation.c.image_id.in_(list(image_ids)))
        if annotation_ids is not None:
            conditions.append(annotation.c.id.in_(list(annotation_ids)))
        if labels is not None:
            conditions.append(annotation.c.label.in_(list(labels)))
        if origin is not None:
            conditions.append(annotation.c.origin.like(origin.replace("*", "%")))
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
    ) -> list[ColumnElement[bool]]:
        conditions = [
            annotation.c.confidence.is_not(None),
            annotation.c.confidence >= min_confidence,
            *self._annotation_scope(
                image_ids=image_ids, annotation_ids=annotation_ids, labels=labels, origin=origin
            ),
        ]
        if video_id is not None:
            conditions.append(
                annotation.c.image_id.in_(select(frame.c.image_id).where(frame.c.video_id == video_id))
            )
        return conditions

    def predictions_matching(self, **scope: object) -> list[Annotation]:
        """The proposals an accept or discard with the same scope would touch."""
        with connection() as conn:
            rows = (
                conn.execute(
                    select(annotation).where(*self._prediction_scope(**scope)).order_by(annotation.c.id)
                )
                .mappings()
                .all()
            )
        return [Annotation.from_row(r) for r in rows]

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
        )
        with transaction() as conn:
            result = conn.execute(
                update(annotation)
                .where(*conditions)
                .values(confidence=None, user_id=user_id, updated_at=_now())
            )
            return result.rowcount

    def discard_predictions(self, **scope: object) -> int:
        with transaction() as conn:
            return conn.execute(delete(annotation).where(*self._prediction_scope(**scope))).rowcount

    # ------------------------------------------------------- annotation sets
    def annotations_matching(
        self,
        *,
        image_ids: Sequence[int] | None = None,
        annotation_ids: Sequence[int] | None = None,
        labels: Sequence[str] | None = None,
        origin: str | None = None,
        kind: str = "all",
    ) -> list[Annotation]:
        """Annotations, predictions or both, narrowed by any of the filters.

        ``kind`` is ``predictions`` (model proposals), ``annotations`` (accepted
        ones) or ``all``.
        """
        conditions = self._annotation_scope(
            image_ids=image_ids, annotation_ids=annotation_ids, labels=labels, origin=origin
        )
        if kind == "predictions":
            conditions.append(annotation.c.confidence.is_not(None))
        elif kind == "annotations":
            conditions.append(annotation.c.confidence.is_(None))
        elif kind != "all":
            raise ValidationFailed("kind is predictions, annotations or all", kind=kind)
        with connection() as conn:
            rows = (
                conn.execute(select(annotation).where(*conditions).order_by(annotation.c.id)).mappings().all()
            )
        return [Annotation.from_row(r) for r in rows]

    def delete_annotation_ids(self, annotation_ids: Sequence[int]) -> int:
        if not annotation_ids:
            return 0
        with transaction() as conn:
            return conn.execute(
                delete(annotation).where(
                    annotation.c.id.in_(list(annotation_ids)),
                    annotation.c.image_id.in_(self._owned_image_ids()),
                )
            ).rowcount

    def relabel_annotation_ids(self, annotation_ids: Sequence[int], label: str) -> int:
        if not annotation_ids:
            return 0
        with transaction() as conn:
            return conn.execute(
                update(annotation)
                .where(
                    annotation.c.id.in_(list(annotation_ids)),
                    annotation.c.image_id.in_(self._owned_image_ids()),
                )
                .values(label=label, updated_at=_now())
            ).rowcount

    # ----------------------------------------------------- single annotations
    def annotation_by_id(self, annotation_id: int) -> Annotation:
        with connection() as conn:
            row = (
                conn.execute(
                    select(annotation).where(
                        annotation.c.id == annotation_id, annotation.c.image_id.in_(self._owned_image_ids())
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            raise NotFound("Annotation not found", annotation_id=annotation_id)
        return Annotation.from_row(row)

    def update_annotation(
        self, annotation_id: int, updated: Annotation, *, user_id: int | None
    ) -> Annotation:
        """Replace one annotation's label and geometry in place, keeping its id."""
        current = self.annotation_by_id(annotation_id)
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
            conn.execute(update(annotation).where(annotation.c.id == annotation_id).values(**values))
        return self.annotation_by_id(annotation_id)

    def delete_annotation(self, annotation_id: int) -> Annotation:
        current = self.annotation_by_id(annotation_id)
        with transaction() as conn:
            conn.execute(delete(annotation).where(annotation.c.id == annotation_id))
        return current

    def image_rows(self, image_id: int) -> list[dict[str, object]]:
        """Every annotation row of an image, as plain values (for snapshots)."""
        with connection() as conn:
            rows = (
                conn.execute(
                    select(annotation)
                    .where(
                        annotation.c.image_id == image_id, annotation.c.image_id.in_(self._owned_image_ids())
                    )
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
        with transaction() as conn:
            conn.execute(delete(annotation).where(annotation.c.image_id == image_id))
            if rows:
                conn.execute(
                    insert(annotation),
                    [{"image_id": image_id, **{k: r.get(k) for k in columns}} for r in rows],
                )
        return len(rows)

    def set_reviewed(self, image_id: int, user_id: int | None, reviewed: bool = True) -> None:
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id == image_id, image.c.project_id == self.project_id)
                .values(reviewed_at=_now() if reviewed else None, reviewed_by=user_id if reviewed else None)
            )

    # ------------------------------------------------------------ class edits
    def class_usage(self, name: str) -> dict[str, int]:
        owned = annotation.c.image_id.in_(self._owned_image_ids())
        with connection() as conn:
            human = _count(
                conn, annotation, owned, annotation.c.label == name, annotation.c.confidence.is_(None)
            )
            predicted = _count(
                conn, annotation, owned, annotation.c.label == name, annotation.c.confidence.is_not(None)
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
        owned = annotation.c.image_id.in_(self._owned_image_ids())
        with transaction() as conn:
            conn.execute(
                update(project_class)
                .where(project_class.c.project_id == self.project_id, project_class.c.name == old)
                .values(name=new)
            )
            changed = conn.execute(
                update(annotation).where(owned, annotation.c.label == old).values(label=new)
            ).rowcount
        self._carry_class_styles({old: new})
        return changed

    def merge_classes(self, sources: Sequence[str], target: str) -> int:
        """Fold ``sources`` into ``target`` (created if missing). Returns rows relabelled."""
        sources = [s for s in dict.fromkeys(sources) if s != target]
        missing = [s for s in sources if s not in self.classes()]
        if missing:
            raise NotFound("Class not found", names=missing)
        self.add_classes([target])
        owned = annotation.c.image_id.in_(self._owned_image_ids())
        with transaction() as conn:
            moved = conn.execute(
                update(annotation).where(owned, annotation.c.label.in_(sources)).values(label=target)
            ).rowcount
            conn.execute(
                delete(project_class).where(
                    project_class.c.project_id == self.project_id, project_class.c.name.in_(sources)
                )
            )
        self._carry_class_styles(dict.fromkeys(sources))
        return moved

    def delete_class(self, name: str, *, delete_annotations: bool = False) -> int:
        """Remove a class; refuses while annotations use it unless told to delete them."""
        if name not in self.classes():
            raise NotFound("Class not found", name=name)
        usage = self.class_usage(name)
        owned = annotation.c.image_id.in_(self._owned_image_ids())
        if (usage["annotations"] or usage["predictions"]) and not delete_annotations:
            raise ValidationFailed("Class is still in use", name=name, **usage)
        with transaction() as conn:
            removed = conn.execute(delete(annotation).where(owned, annotation.c.label == name)).rowcount
            conn.execute(
                delete(project_class).where(
                    project_class.c.project_id == self.project_id, project_class.c.name == name
                )
            )
        self._carry_class_styles({name: None})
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
                    .where(project_class.c.project_id == self.project_id, project_class.c.name == name)
                    .values(position=position)
                )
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

    def set_labeling_guide(self, text: str) -> None:
        with transaction() as conn:
            conn.execute(update(project).where(project.c.id == self.project_id).values(labeling_guide=text))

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
            annotation.c.image_id.in_(image_ids if image_ids is not None else self._owned_image_ids())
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
            deleted = conn.execute(delete(annotation).where(*conditions)).rowcount
            if unmark_reviewed and predictions is not True:
                target = (
                    image.c.id.in_(image_ids)
                    if image_ids is not None
                    else image.c.project_id == self.project_id
                )
                conn.execute(update(image).where(target).values(reviewed_at=None, reviewed_by=None))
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
            return conn.execute(
                select(video.c.id).where(video.c.project_id == self.project_id, video.c.path == record.path)
            ).scalar_one()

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
                        image.c.project_id == self.project_id, image.c.path.in_(paths)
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

    # ------------------------------------------------------------- statistics
    def statistics(self) -> ProjectStatistics:
        owned = self._owned_image_ids()
        human = annotation.c.confidence.is_(None)
        with connection() as conn:
            total = _count(conn, image, image.c.project_id == self.project_id)
            annotated = conn.execute(
                select(func.count(func.distinct(annotation.c.image_id))).where(
                    human, annotation.c.image_id.in_(owned)
                )
            ).scalar_one()
            reviewed = _count(
                conn,
                image,
                image.c.project_id == self.project_id,
                image.c.reviewed_at.is_not(None),
            )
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
                ).scalars()
            )
        return ProjectStatistics(total, annotated, reviewed, distribution, per_image)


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
