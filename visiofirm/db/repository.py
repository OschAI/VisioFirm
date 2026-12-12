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
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from sqlalchemy import Connection, Table, delete, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Select
from sqlalchemy.sql.dml import Insert

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import (
    annotation,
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
    """The geometry columns for one annotation: box, polygon, 3D box, or none."""
    box = item.box
    return {
        "x": box.x if box else None,
        "y": box.y if box else None,
        "width": box.width if box else None,
        "height": box.height if box else None,
        "rotation": item.rotation,
        "segmentation": json.dumps(list(item.polygon.points)) if item.polygon else None,
        "box3d": json.dumps(item.box3d.as_values()) if item.box3d else None,
    }


def _identity(item: Annotation) -> Annotation:
    """Strip row identity so two annotations compare by content alone."""
    return replace(item, annotation_id=None, image_id=None, user_id=None)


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
            return _count(conn, image, owned) - before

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
    ) -> int:
        """Replace everything on an image with what the annotator just drew.

        Clearing predictions as well is deliberate: accepting a frame means the
        proposals have been adjudicated. With ``keep_predictions`` -- a draft
        saved while the annotator is still working -- items that carry a
        confidence are written back as proposals instead, so saving one edited
        box does not accept every other proposal on the image.
        """
        unique = list(dict.fromkeys(_identity(a) for a in annotations))
        from visiofirm.db.tables import _now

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

    def add_predictions(self, image_id: int, annotations: Sequence[Annotation]) -> int:
        """Append model proposals, leaving human annotations untouched."""
        rows = [
            {
                "image_id": image_id,
                "kind": str(a.kind),
                "label": a.label,
                "confidence": a.confidence or 0.0,
                **_geometry(a),
            }
            for a in annotations
        ]
        if not rows:
            return 0
        with transaction() as conn:
            conn.execute(insert(annotation), rows)
        return len(rows)

    def accept_predictions(
        self, *, user_id: int | None, min_confidence: float = 0.0, video_id: int | None = None
    ) -> int:
        """Promote model proposals to human annotations ("blind trust")."""
        conditions = [
            annotation.c.confidence.is_not(None),
            annotation.c.confidence >= min_confidence,
            annotation.c.image_id.in_(self._owned_image_ids()),
        ]
        if video_id is not None:
            conditions.append(
                annotation.c.image_id.in_(select(frame.c.image_id).where(frame.c.video_id == video_id))
            )
        with transaction() as conn:
            result = conn.execute(
                update(annotation).where(*conditions).values(confidence=None, user_id=user_id)
            )
            return result.rowcount

    def delete_annotations(
        self,
        *,
        image_id: int | None = None,
        video_id: int | None = None,
        frame_range: tuple[int, int] | None = None,
        user_id: int | None = None,
        predictions: bool | None = None,
        unmark_reviewed: bool = True,
    ) -> int:
        """Delete annotations by any combination of scope filters."""
        with transaction() as conn:
            image_ids = self._resolve_image_ids(conn, image_id, video_id, frame_range)
            scope = (
                annotation.c.image_id.in_(image_ids)
                if image_ids is not None
                else annotation.c.image_id.in_(self._owned_image_ids())
            )
            conditions = [scope]
            if user_id is not None:
                conditions.append(annotation.c.user_id == user_id)
            if predictions is True:
                conditions.append(annotation.c.confidence.is_not(None))
            elif predictions is False:
                conditions.append(annotation.c.confidence.is_(None))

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
        statement = select(frame.c.image_id).where(frame.c.video_id == video_id)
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
