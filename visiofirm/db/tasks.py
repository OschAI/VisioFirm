"""The tasks of a project: what each asks of its annotators, in their order."""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import (
    ColumnElement,
    Connection,
    and_,
    delete,
    exists,
    false,
    func,
    insert,
    or_,
    select,
    update,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql.expression import ScalarSelect

from visiofirm.annotypes import ProjectTask, get_type
from visiofirm.db.class_guard import ClassAction, ClassEdit, ask
from visiofirm.db.engine import connection, count_rows, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_set,
    frame,
    project_class,
    project_task,
    set_annotation,
    timeline_item,
    video,
    video_track,
)
from visiofirm.domain import SetupType
from visiofirm.errors import AlreadyStored, Conflict, NotFound, ValidationFailed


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
    task_id: int = conn.execute(
        insert(project_task)
        .values(
            project_id=project_id,
            key=key or kind.key,
            type_key=kind.key,
            type_version=kind.version,
            name=name or kind.label,
            config=config,
            position=position,
        )
        .returning(project_task.c.id)
    ).scalar_one()
    return task_id


def insert_preset_task(conn: Connection, project_id: int, setup_type: SetupType) -> int:
    """Give a preset project its one task, of the preset's type, keyed by the type; its id."""
    return insert_task(conn, project_id, setup_type.preset_type or "")


def class_task(scope: ProjectScope) -> int | ScalarSelect[int]:
    """The id of the task whose classes these are: the bound one, else the first, found by the statement itself."""
    if scope.bound_task is not None:
        return scope.bound_task.task_id
    return (
        select(project_task.c.id)
        .where(project_task.c.project_id == scope.project_id, project_task.c.archived_at.is_(None))
        .order_by(project_task.c.position, project_task.c.id)
        .limit(1)
        .scalar_subquery()
    )


def items_of_task(conn: Connection, scope: ProjectScope, task_id: int) -> tuple[list[int], list[int]]:
    """The images and videos that carry any annotation, set object or timeline item of a task."""
    annotated = select(annotation.c.image_id).where(annotation.c.task_id == task_id)
    # Set objects belong to annotation sets, whose image carries the agreement column.
    in_sets = (
        select(annotation_set.c.image_id)
        .join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
        .where(set_annotation.c.task_id == task_id)
    )
    images = {*conn.execute(annotated).scalars(), *conn.execute(in_sets).scalars()}
    timed = select(timeline_item.c.video_id).where(timeline_item.c.task_id == task_id).distinct()
    videos = list(conn.execute(timed).scalars())
    if scope.setup_type.media == "video":
        drawn = (
            select(frame.c.video_id)
            .join(annotation, annotation.c.image_id == frame.c.image_id)
            .where(annotation.c.task_id == task_id)
            .distinct()
        )
        videos.extend(conn.execute(drawn).scalars())
    return sorted(images), list(dict.fromkeys(videos))


def tracks_of(scope: ProjectScope, task: ProjectTask) -> ColumnElement[bool]:
    """The tracks of a task, which names none itself: those whose boxes are all the task's.

    One without boxes is the task's too, unless another task that draws, archived or not, has its class.
    """
    if scope.setup_type.media != "video" or not _draws(task):
        return false()
    others = [t.task_id for t in Tasks(scope).all(archived=True) if t.task_id != task.task_id and _draws(t)]
    videos = select(video.c.id).where(video.c.project_id == scope.project_id)
    box = exists().where(annotation.c.track_id == video_track.c.id)
    claimed = exists().where(project_class.c.task_id.in_(others), project_class.c.name == video_track.c.label)
    return and_(
        video_track.c.video_id.in_(videos),
        ~box.where(annotation.c.task_id != task.task_id),
        or_(box.where(annotation.c.task_id == task.task_id), ~claimed),
    )


def _draws(task: ProjectTask) -> bool:
    return task.type.scope != "timeline"


def holds_work(usage: Mapping[str, int]) -> bool:
    """Whether a task's usage counts anything a deletion would lose."""
    return any(usage[key] for key in _WORK)


_WORK = ("annotations", "predictions", "set_objects", "timeline_items", "tracks")


class Tasks:
    """The tasks of one project. Each change waits for the one before it, and then reads what that one stored."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    # ------------------------------------------------------------------ read
    def all(self, *, archived: bool = False) -> list[ProjectTask]:
        """In their order; archived ones only when asked."""
        statement = select(project_task).where(project_task.c.project_id == self._scope.project_id)
        if not archived:
            statement = statement.where(project_task.c.archived_at.is_(None))
        with connection() as conn:
            rows = conn.execute(statement.order_by(project_task.c.position, project_task.c.id)).mappings()
            return [_task(row) for row in rows]

    def hold(self, conn: Connection) -> list[ProjectTask]:
        """Every one, archived too, in their order. They stay until the transaction ends: whoever deletes one waits.

        What is stored under a task is stored after this, and after the images it is on are held.
        """
        ours = select(project_task).where(project_task.c.project_id == self._scope.project_id)
        held = ours.order_by(project_task.c.id).with_for_update(read=True, key_share=True)
        tasks = [_task(row) for row in conn.execute(held).mappings()]
        return sorted(tasks, key=lambda task: (task.position, task.task_id))

    def named(self, key: str) -> ProjectTask:
        """The task with this key, archived or not."""
        found = next((task for task in self.all(archived=True) if task.key == key), None)
        if found is None:
            raise NotFound("Task not found", task=key, tasks=[task.key for task in self.all()])
        return found

    def current(self) -> ProjectTask:
        """The task the repository is bound to, else the project's first: a preset's only one."""
        if self._scope.bound_task is not None:
            return self._scope.bound_task
        tasks = self.all()
        if not tasks:
            with connection() as conn:
                self._scope.read_info(conn)  # the project was deleted meanwhile: that is what to say
            raise ValidationFailed(
                "This project has no task yet: add one first", project=self._scope.root.name
            )
        return tasks[0]

    def stored(self) -> ProjectTask:
        """The same for a change, which finds it as it is by now: ``NotFound`` once somebody removed it."""
        bound = self._scope.bound_task
        if bound is None:
            return self.current()
        found = next((task for task in self.all(archived=True) if task.task_id == bound.task_id), None)
        if found is None:
            raise NotFound("Task not found", task=bound.key, tasks=[task.key for task in self.all()])
        return found

    def usage(self, key: str) -> dict[str, int]:
        """What a task holds: classes, annotations and predictions, objects in people's sets, timeline items
        and tracks."""
        task = self.named(key)
        with connection() as conn:
            return _usage(conn, self._scope, task)

    # ----------------------------------------------------------------- write
    def add(self, key: str, type_key: str, name: str, config: str = "{}") -> ProjectTask:
        """A new task after the others."""
        with self._scope.changing() as conn:
            last = func.coalesce(func.max(project_task.c.position), -1)
            position = conn.execute(
                select(last + 1).where(project_task.c.project_id == self._scope.project_id)
            ).scalar_one()
            try:
                insert_task(
                    conn,
                    self._scope.project_id,
                    type_key,
                    key=key,
                    name=name,
                    config=config,
                    position=position,
                )
            except AlreadyStored:
                raise Conflict("A task with this key already exists", task=key) from None
        return self.named(key)

    def update(
        self, key: str, *, name: str | None = None, config: str | None = None, position: int | None = None
    ) -> ProjectTask:
        """Rename a task, change its options or move it; ``None`` leaves a value as it is."""
        values = {k: v for k, v in (("name", name), ("config", config)) if v is not None}
        with self._scope.changing() as conn:
            task_id = self.named(key).task_id
            if values:
                conn.execute(update(project_task).where(project_task.c.id == task_id).values(**values))
            if position is not None:
                order = [task.task_id for task in self.all(archived=True) if task.task_id != task_id]
                order.insert(max(0, min(position, len(order))), task_id)
                for index, moved in enumerate(order):
                    conn.execute(
                        update(project_task).where(project_task.c.id == moved).values(position=index)
                    )
        return self.named(key)

    def remove(self, key: str) -> None:
        """Delete an empty task with its classes; refused while it holds work, or is the last one."""
        with self._scope.changing() as conn:
            task = self.named(key)
            # Every object names its task: whoever is storing one is waited for here, and is then counted.
            conn.execute(select(project_task.c.id).where(project_task.c.id == task.task_id).with_for_update())
            usage = _usage(conn, self._scope, task)
            if holds_work(usage):
                raise Conflict(
                    "This task holds annotations: archive it instead (archive=true)", task=key, **usage
                )
            self._keep_one(task)
            self._ask("delete_task", task)
            conn.execute(delete(project_task).where(project_task.c.id == task.task_id))

    def clear(self) -> None:
        """Take away the tasks that a new project starts with: a template brings its own."""
        with transaction() as conn:
            conn.execute(delete(project_task).where(project_task.c.project_id == self._scope.project_id))

    def archive(self, key: str, archived: bool = True) -> ProjectTask:
        """Hide a task and its work from the editor and exports, keeping both; or bring it back."""
        with self._scope.changing_objects() as conn:
            task = self.named(key)
            if archived:
                self._keep_one(task)
            if archived != task.archived:
                self._ask("archive_task", task)
            conn.execute(
                update(project_task)
                .where(project_task.c.id == task.task_id)
                .values(archived_at=_now() if archived else None)
            )
            images, videos = items_of_task(conn, self._scope, task.task_id)
            self._scope.refresh_columns_of_many(conn, images, video_ids=videos)
        return self.named(key)

    def _ask(self, action: ClassAction, task: ProjectTask) -> None:
        """A task takes its classes with it, or brings them back: whether the class list may change so."""

        def edits() -> list[ClassEdit]:
            has = select(project_class.c.id).where(project_class.c.task_id == task.task_id).limit(1)
            with connection() as conn:
                return [ClassEdit(action, task=task.key)] if conn.execute(has).first() else []

        ask(self._scope, edits)

    def _keep_one(self, going: ProjectTask) -> None:
        if len(self.all()) == 1 and not going.archived:
            raise ValidationFailed("A project keeps at least one task", task=going.key)


def _usage(conn: Connection, scope: ProjectScope, task: ProjectTask) -> dict[str, int]:
    task_id = task.task_id
    drawn = annotation.c.task_id == task_id
    return {
        "classes": count_rows(conn, project_class, project_class.c.task_id == task_id),
        "annotations": count_rows(conn, annotation, drawn, annotation.c.confidence.is_(None)),
        "predictions": count_rows(conn, annotation, drawn, annotation.c.confidence.is_not(None)),
        "set_objects": count_rows(conn, set_annotation, set_annotation.c.task_id == task_id),
        "timeline_items": count_rows(conn, timeline_item, timeline_item.c.task_id == task_id),
        "tracks": count_rows(conn, video_track, tracks_of(scope, task)),
    }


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
