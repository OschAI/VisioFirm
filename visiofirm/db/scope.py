"""What every query of one project shares: which project, which of its tasks, and what its writes leave to do."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Connection, FromClause, select, update
from sqlalchemy.sql import ColumnElement, Select
from sqlalchemy.sql.base import ReadOnlyColumnCollection
from sqlalchemy.sql.elements import KeyedColumnElement

from visiofirm.annotypes import ProjectTask
from visiofirm.db.columns import stale
from visiofirm.db.columns.stored import has_columns, refresh_items
from visiofirm.db.engine import among, atomic, connection, lock_selected, locked, transaction
from visiofirm.db.records import ProjectInfo, project_info
from visiofirm.db.tables import _now, annotation, frame, image, project, project_task, video
from visiofirm.domain import SetupType
from visiofirm.errors import NotFound

# Any table: SQLAlchemy's own ``Table`` stands for one whose columns are ``Any``.
AnyTable = FromClause[ReadOnlyColumnCollection[str, KeyedColumnElement[object]]]


@dataclass(slots=True)
class PendingColumns:
    """The images and videos whose custom columns wait for the end of a :meth:`ProjectScope.columns_once`.

    It belongs to one request, on one thread: nothing guards it against two.
    """

    waiting: bool = False
    images: set[int] = field(default_factory=set)
    videos: set[int] = field(default_factory=set)

    def clear(self) -> None:
        self.waiting = False
        self.images.clear()
        self.videos.clear()


class ProjectScope:
    """One project, or one task of it, as the repositories of its features see it.

    Bound to a task, every class and annotation read and write is that task's
    alone. Unbound, annotations are the whole project's, and classes are its
    first task's -- which is all of a preset's.
    """

    def __init__(self, project_id: int, root: Path, bound_task: ProjectTask | None = None) -> None:
        self.project_id = project_id
        self.root = root
        self.bound_task = bound_task
        self._pending = PendingColumns()
        self._setup_type: SetupType | None = None

    def for_task(self, task: ProjectTask) -> ProjectScope:
        """The same project bound to one task. What waits for :meth:`columns_once` is shared with it."""
        bound = copy(self)
        bound.bound_task = task
        return bound

    def read_info(self, conn: Connection) -> ProjectInfo:
        row = conn.execute(select(project).where(project.c.id == self.project_id)).mappings().first()
        if row is None:
            raise NotFound("Project metadata missing", project_id=self.project_id)
        return project_info(row)

    @property
    def setup_type(self) -> SetupType:
        """The preset the project was created from, for good; its media, not its geometry, which is each task's."""
        if self._setup_type is None:
            with connection() as conn:
                return self._setup_type_on(conn)
        return self._setup_type

    def _setup_type_on(self, conn: Connection) -> SetupType:
        """The same for a caller in a transaction, whose own connection it reads on the first time."""
        if self._setup_type is None:
            self._setup_type = self.read_info(conn).setup_type
        return self._setup_type

    # ------------------------------------------------------------- conditions
    def images(self) -> Select[tuple[object, ...]]:
        return select(image).where(image.c.project_id == self.project_id)

    def owned_image_ids(self) -> Select[int]:
        """Every image of the project, for a statement that begins with them."""
        return select(image.c.id).where(image.c.project_id == self.project_id)

    def owned(self) -> ColumnElement[bool]:
        """An annotation is this project's, for a statement that finds it by its task, its image or its id.

        Looked up from each annotation: against :meth:`owned_image_ids`, SQLite would first list every image of
        the project, and PostgreSQL would go over them for each annotation while it has not counted them.
        """
        project_id = select(image.c.project_id).where(image.c.id == annotation.c.image_id)
        return project_id.correlate(annotation).scalar_subquery() == self.project_id

    def in_scope(self, table: AnyTable) -> ColumnElement[bool]:
        """Rows of the bound task; unbound, of every task not archived."""
        if self.bound_task is not None:
            return table.c.task_id == self.bound_task.task_id
        return self.of_active_tasks(table)

    def of_active_tasks(self, table: AnyTable) -> ColumnElement[bool]:
        """Rows of every task not archived, whatever task is bound."""
        return table.c.task_id.in_(
            select(project_task.c.id).where(
                project_task.c.project_id == self.project_id, project_task.c.archived_at.is_(None)
            )
        )

    # ---------------------------------------------------------- before a write
    # In this order: the project, its images, its videos, their tracks, its tasks (``Tasks.hold``), prediction runs.
    def lock(self, conn: Connection) -> None:
        """Whoever changes the project's tasks, classes or columns next waits, and then reads what this stored."""
        if not locked(conn, select(project.c.id).where(project.c.id == self.project_id)):
            raise NotFound("Project not found", project_id=self.project_id)

    @contextmanager
    def changing(self) -> Iterator[Connection]:
        """A transaction that has the project's :meth:`lock` before it reads what it changes."""
        with atomic(), transaction() as conn:  # atomic: on SQLite only that keeps others from writing at once
            self.lock(conn)
            yield conn

    @contextmanager
    def changing_objects(self) -> Iterator[Connection]:
        """The same for objects of any image: whoever is saving one is waited for, and those who save next wait."""
        with self.changing() as conn:
            self.lock_images(conn)
            yield conn

    def lock_images(self, conn: Connection) -> None:
        lock_selected(conn, self.owned_image_ids().order_by(image.c.id))

    def lock_videos(self, conn: Connection) -> None:
        """What hangs on a video itself: its answers, events and segments."""
        owned = select(video.c.id).where(video.c.project_id == self.project_id)
        lock_selected(conn, owned.order_by(video.c.id))

    def hold_images(self, conn: Connection, image_ids: Collection[int]) -> list[int]:
        """The same for these images: those of them that are the project's and still there, in order."""
        if not image_ids:
            return []
        these = self.owned_image_ids().where(among(image.c.id, set(image_ids)))
        return locked(conn, these.order_by(image.c.id))

    @contextmanager
    def holding(self, image_ids: Collection[int]) -> Iterator[list[int]]:
        """One transaction that has these images before it reads what it changes on them; gives those held."""
        with atomic(), connection() as conn:
            yield self.hold_images(conn, image_ids)

    # ----------------------------------------------------------- after a write
    def touch(self, conn: Connection, image_ids: Iterable[int | None]) -> None:
        """Mark images as just updated (annotation content changed)."""
        ids = _distinct(image_ids)
        if ids:
            conn.execute(
                update(image)
                .where(among(image.c.id, ids), image.c.project_id == self.project_id)
                .values(updated_at=_now())
            )

    def refresh_columns(
        self, conn: Connection, image_ids: Iterable[int | None] = (), *, video_ids: Iterable[int | None] = ()
    ) -> None:
        """Refresh custom column values for the items whose annotations or values changed."""
        images, videos = _distinct(image_ids), _distinct(video_ids)
        if not images and not videos:
            return
        if self._pending.waiting:
            self._pending.images.update(images)
            self._pending.videos.update(videos)
            return
        if self._setup_type_on(conn).media != "video":
            refresh_items(conn, self, "image", images)
            return
        shown = set(videos)
        if images:
            shown.update(
                conn.execute(
                    select(frame.c.video_id).where(among(frame.c.image_id, images)).distinct()
                ).scalars()
            )
        refresh_items(conn, self, "video", sorted(shown))

    def refresh_columns_of_many(
        self, conn: Connection, image_ids: Collection[int], *, video_ids: Collection[int] = ()
    ) -> None:
        """The same for a change of any number of items: that of many has its columns follow after the commit."""
        images, videos = set(image_ids), set(video_ids)
        if self._pending.waiting or len(images) + len(videos) <= stale.MANY:
            self.refresh_columns(conn, sorted(images), video_ids=sorted(videos))
        elif has_columns(conn, self):
            stale.leave(self)

    @contextmanager
    def columns_once(self) -> Iterator[None]:
        """Writes to many images: refresh their column values together at the end, not at each write.

        That holds for writes through any copy of this scope; a block inside another ends with the outer one.
        For one thread, in one request. A block that fails drops its refreshes, so it belongs inside
        :func:`~visiofirm.db.engine.atomic`, which takes its writes back too.
        """
        pending = self._pending
        if pending.waiting:
            yield
            return
        pending.waiting = True
        try:
            yield
            images, videos = sorted(pending.images), sorted(pending.videos)
        finally:
            pending.clear()
        with transaction() as conn:
            self.refresh_columns(conn, images, video_ids=videos)

    def mark_changed(self, image_ids: Collection[int]) -> None:
        """After a write to these images' annotations that did not go through a repository."""
        with transaction() as conn:
            self.touch(conn, image_ids)
            self.refresh_columns(conn, image_ids)


def _distinct(ids: Iterable[int | None]) -> list[int]:
    return list(dict.fromkeys(int(i) for i in ids if i is not None))
