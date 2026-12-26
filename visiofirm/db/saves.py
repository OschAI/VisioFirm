"""The log of an image's saves: one row per change of its final annotation or of a person's own set.

One person's drafts of it, one after another, are one row: the editor saves one after each edit.
Of a video's frames only the drafts saved one frame at a time are here, to tell whether the next goes on from them.
Written by every service that changes annotations, the bulk ones too;
``annotation_sets.saves`` reads it under the blind-mode rule, for the
editor's history panel. Writing or discarding predictions changes no
annotation. A change of the schema (a class renamed, an attribute removed, a
task archived) is in the project's schema versions, not here.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import (
    Column,
    ColumnElement,
    Connection,
    Integer,
    ScalarSelect,
    Select,
    String,
    and_,
    delete,
    func,
    insert,
    literal,
    select,
)

from visiofirm.core.actor import current as current_actor
from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import (
    _now,
    annotation,
    annotation_save,
    annotation_set,
    image,
    set_annotation,
    users,
)
from visiofirm.schemas.sets import SaveAction

# A draft made this long after the last one of the same person begins a row of its own.
DRAFTS_GO_ON = timedelta(minutes=30)

# The image, the set, who, from where, what, and how many objects.
_Saves = Select[int, int | None, int, str, SaveAction, int]


@dataclass(frozen=True, slots=True)
class Save:
    """A change of an image's final annotation, or with a ``set_id`` of a person's own."""

    save_id: int
    action: SaveAction
    set_id: int | None
    user_id: int | None
    user_name: str | None
    origin: str | None
    objects: int
    saved_at: datetime


class Saves:
    """What was saved on the project's images and sets, by whoever acts at the moment."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def of_image(self, image_id: int, limit: int) -> list[Save]:
        """The newest first."""
        statement = (
            select(annotation_save, users.c.first_name, users.c.last_name)
            .outerjoin(users, users.c.id == annotation_save.c.user_id)
            .where(annotation_save.c.image_id == image_id)
            .order_by(annotation_save.c.id.desc())
            .limit(limit)
        )
        with connection() as conn:
            return [
                Save(
                    save_id=row["id"],
                    action=row["action"],
                    set_id=row["set_id"],
                    user_id=row["user_id"],
                    user_name=None
                    if row["first_name"] is None
                    else f"{row['first_name']} {row['last_name']}".strip(),
                    origin=row["origin"],
                    objects=row["objects"],
                    saved_at=row["created_at"],
                )
                for row in conn.execute(statement).mappings()
            ]

    def record(self, image_id: int, action: SaveAction, objects: int, *, set_id: int) -> None:
        """Log a save of a person's set, with how many objects it has."""
        if self._scope.setup_type.is_video:
            return
        who = current_actor()
        with transaction() as conn:
            if action == "draft":
                _drop_draft_before(conn, annotation_save.c.set_id == set_id)
            conn.execute(
                insert(annotation_save).values(
                    image_id=image_id,
                    set_id=set_id,
                    user_id=who.user_id,
                    origin=who.origin,
                    action=action,
                    objects=objects,
                )
            )

    def record_many(
        self,
        image_ids: Iterable[int | None],
        action: SaveAction,
        *,
        set_ids: Collection[int] = (),
    ) -> None:
        """Log one change of some images' final annotations and of some sets, with how many objects each has now.

        A video is saved frame by frame, so its frames keep no log.
        """
        ids = sorted({image_id for image_id in image_ids if image_id is not None})
        if not (ids or set_ids) or self._scope.setup_type.is_video:
            return
        with transaction() as conn:
            if ids:
                _log_images(conn, action, self._drawn(), ids)
            if set_ids:
                _log_sets(conn, action, _in_set(), set_ids)

    def record_drafts(self, image_ids: Collection[int]) -> set[int]:
        """Log a draft of some images' final annotations, or of a video's frames; those where the person's last goes on."""
        with transaction() as conn:
            finals = and_(among(annotation_save.c.image_id, image_ids), annotation_save.c.set_id.is_(None))
            going_on = _drop_draft_before(conn, finals)
            _log_images(conn, "draft", self._drawn(), sorted(image_ids))
        return going_on

    def end_drafts(self, image_ids: Collection[int]) -> None:
        """Frames of a video were approved, or saved several together: the next draft of one begins anew."""
        with transaction() as conn:
            conn.execute(delete(annotation_save).where(among(annotation_save.c.image_id, image_ids)))

    def lock_then_record(self, find: Callable[[], tuple[list[int], list[int]]], action: SaveAction) -> None:
        """Keep others from saving, then log a change that leaves every count as it is, before it happens.

        ``find`` gives the images and sets the change concerns. They are counted first, so that nobody waits
        for that. Those deleted since are left out, and those that a save added are counted under the lock.
        """
        images, sets = find()
        counted = not self._scope.setup_type.is_video
        with transaction() as conn:
            images_by_count = _by_count(conn, image.c.id, self._drawn(), images) if counted else {}
            sets_by_count = _by_count(conn, annotation_set.c.id, _in_set(), sets) if counted else {}
            self._scope.lock_images(conn)
            for objects, ids in images_by_count.items():
                _log_images(conn, action, literal(objects), ids)
            for objects, ids in sets_by_count.items():
                _log_sets(conn, action, literal(objects), ids)
        images_now, sets_now = find()
        self.record_many(set(images_now) - set(images), action, set_ids=set(sets_now) - set(sets))

    def _drawn(self) -> ScalarSelect[int]:
        """How many objects an image's final annotation has."""
        of_image = select(func.count()).where(
            annotation.c.image_id == image.c.id,
            annotation.c.confidence.is_(None),
            self._scope.of_active_tasks(annotation),
        )
        return of_image.scalar_subquery()


def _in_set() -> ScalarSelect[int]:
    """How many objects an annotation set has."""
    return select(func.count()).where(set_annotation.c.set_id == annotation_set.c.id).scalar_subquery()


def _by_count(
    conn: Connection, key: Column[int], objects: ScalarSelect[int], ids: Collection[int]
) -> dict[int, list[int]]:
    """The images or sets that have each number of objects: few numbers, however many images."""
    if not ids:
        return {}
    found: dict[int, list[int]] = {}
    for row_id, count in conn.execute(select(key, objects).where(among(key, ids))):
        found.setdefault(count, []).append(row_id)
    return found


def _drop_draft_before(conn: Connection, of: ColumnElement[bool]) -> set[int]:
    """The draft about to be logged takes the place of the last save, where that is the same person's own draft.

    The images where it was.
    """
    who, saves = current_actor(), annotation_save.c
    last = select(func.max(saves.id)).where(of).group_by(saves.image_id)
    going_on = (saves.action == "draft", saves.user_id == who.user_id, saves.origin == who.origin)
    recent = saves.created_at > _now() - DRAFTS_GO_ON
    dropped = delete(annotation_save).where(saves.id.in_(last), *going_on, recent).returning(saves.image_id)
    return set(conn.execute(dropped).scalars())


def _log_images(
    conn: Connection, action: SaveAction, objects: ColumnElement[int], ids: Collection[int]
) -> None:
    _log(conn, _saves(action, image.c.id, literal(None, Integer), objects).where(among(image.c.id, ids)))


def _log_sets(
    conn: Connection, action: SaveAction, objects: ColumnElement[int], ids: Collection[int]
) -> None:
    """Whoever is deleting one of the sets is waited for, and that set left out."""
    found = _saves(action, annotation_set.c.image_id, annotation_set.c.id, objects)
    there = found.with_for_update(read=True, key_share=True, of=annotation_set)
    _log(conn, there.where(among(annotation_set.c.id, ids)))


def _saves(
    action: SaveAction, image_id: Column[int], set_id: ColumnElement[int | None], objects: ColumnElement[int]
) -> _Saves:
    who = current_actor()
    return select(
        image_id,
        set_id,
        literal(who.user_id, Integer),
        literal(who.origin, String),
        literal(action),
        objects,
    ).order_by(image_id)


def _log(conn: Connection, saves: _Saves) -> None:
    """The rows of any number of images or sets, in one statement: others may be waiting for them."""
    names = ["image_id", "set_id", "user_id", "origin", "action", "objects"]
    conn.execute(insert(annotation_save).from_select(names, saves))
