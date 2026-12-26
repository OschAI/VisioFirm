"""What a change of a class does to everything labelled with it: objects, people's sets, timelines and tracks.

:class:`~visiofirm.db.classes.Classes` changes the class itself, and has the project locked before it calls
these, and its images too but for :func:`fit_attributes`, which locks them itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import chain

from sqlalchemy import Column, ColumnElement, Connection, Update, bindparam, delete, select, update

from visiofirm.annotypes import ProjectTask
from visiofirm.core.fields import AttributeDef, dump_values, load_values, reconcile_values
from visiofirm.db.engine import among, as_list, in_list, lock_selected
from visiofirm.db.scope import AnyTable, ProjectScope
from visiofirm.db.tables import (
    annotation,
    annotation_set,
    run_prediction,
    set_annotation,
    timeline_item,
    video_track,
)
from visiofirm.db.tasks import tracks_of

# Each row of these is one object somebody sees. A run's copy of its predictions is not.
_OBJECTS = (annotation, set_annotation, timeline_item)


def _labelled(table: AnyTable, task: ProjectTask, names: Sequence[str]) -> ColumnElement[bool]:
    return (table.c.task_id == task.task_id) & table.c.label.in_(names)


def items_labelled(conn: Connection, task: ProjectTask, names: Sequence[str]) -> tuple[list[int], list[int]]:
    """The images and videos with an object of these classes."""
    drawn = select(annotation.c.image_id).where(_labelled(annotation, task, names))
    in_sets = (
        select(annotation_set.c.image_id)
        .join(set_annotation, set_annotation.c.set_id == annotation_set.c.id)
        .where(_labelled(set_annotation, task, names))
    )
    timed = select(timeline_item.c.video_id).where(_labelled(timeline_item, task, names))
    images = chain(conn.execute(drawn).scalars(), conn.execute(in_sets).scalars())
    return list(images), list(conn.execute(timed).scalars())


def relabel(
    conn: Connection, scope: ProjectScope, task: ProjectTask, names: Sequence[str], label: str
) -> int:
    """Give everything of the classes ``names`` this label; how many objects that were."""
    changed = 0
    for table in _OBJECTS:
        named = _labelled(table, task, names)
        changed += conn.execute(update(table).where(named).values(label=label)).rowcount
    conn.execute(update(run_prediction).where(_labelled(run_prediction, task, names)).values(label=label))
    if scope.setup_type.is_video:
        named = tracks_of(scope, task) & video_track.c.label.in_(names)
        lock_selected(conn, select(video_track.c.id).where(named).order_by(video_track.c.id))
        conn.execute(update(video_track).where(named).values(label=label))
    return changed


def delete_labelled(conn: Connection, scope: ProjectScope, task: ProjectTask, name: str) -> int:
    """Delete everything of one class; how many objects that were."""
    if scope.setup_type.is_video:  # first, while their boxes say whose they are
        conn.execute(delete(video_track).where(tracks_of(scope, task), video_track.c.label == name))
    removed = 0
    for table in _OBJECTS:
        removed += conn.execute(delete(table).where(_labelled(table, task, [name]))).rowcount
    conn.execute(delete(run_prediction).where(_labelled(run_prediction, task, [name])))
    return removed


# ---------------------------------------------------------------- attributes
@dataclass(frozen=True, slots=True)
class _Stored:
    """Where one table keeps attribute values, and the column that says whose they are."""

    row_id: Column[int]
    values: Column[str]
    owner: Column[int]
    change: Update
    empty: str | None = None  # what is stored for no values


_ON_IMAGES = _Stored(annotation.c.id, annotation.c.attributes, annotation.c.image_id, update(annotation))
_IN_SETS = _Stored(
    set_annotation.c.id, set_annotation.c.attributes, set_annotation.c.set_id, update(set_annotation)
)
_ON_TIMELINES = _Stored(
    timeline_item.c.id,
    timeline_item.c["values"],
    timeline_item.c.video_id,
    update(timeline_item),
    empty="{}",
)
_ON_TRACKS = _Stored(video_track.c.id, video_track.c.attributes, video_track.c.video_id, update(video_track))


def fit_attributes(
    conn: Connection, scope: ProjectScope, task: ProjectTask, name: str, attributes: Sequence[AttributeDef]
) -> int:
    """Drop the stored values that a class's attributes do not accept; how many rows that changed.

    What each value becomes is worked out before the images are locked, which keeps everyone who saves waiting.
    """
    of_object = [defn for defn in attributes if defn.scope != "track"]
    fits = [
        _Fit(conn, stored, _labelled(stored.row_id.table, task, [name]), of_object)
        for stored in (_ON_IMAGES, _IN_SETS, _ON_TIMELINES)
    ]
    if scope.setup_type.is_video:
        theirs = tracks_of(scope, task) & (video_track.c.label == name)
        of_track = [defn for defn in attributes if defn.scope == "track"]
        fits.append(_Fit(conn, _ON_TRACKS, theirs, of_track))
    scope.lock_images(conn)
    images, sets, videos, *tracks = [fit.store(conn) for fit in fits]
    in_sets: list[int] = []
    if sets:  # they count in the agreement of their image
        found = select(annotation_set.c.image_id).where(among(annotation_set.c.id, set(sets)))
        in_sets = list(conn.execute(found).scalars())
    scope.refresh_columns_of_many(conn, [*images, *in_sets], video_ids=videos)
    return len(images) + len(sets) + len(videos) + sum(map(len, tracks))


class _Fit:
    """The values of some rows of one table, and what each becomes."""

    def __init__(
        self,
        conn: Connection,
        stored: _Stored,
        chosen: ColumnElement[bool],
        attributes: Sequence[AttributeDef],
    ) -> None:
        self._stored = stored
        self._chosen = chosen & stored.values.is_not(None)
        self._attributes = attributes
        self._fitted: dict[str, str | None] = {}
        for value in conn.execute(select(stored.values).where(self._chosen).distinct()).scalars():
            self._fit(value)

    def _fit(self, value: str) -> str | None:
        if value not in self._fitted:
            kept = reconcile_values(self._attributes, load_values(value))
            self._fitted[value] = dump_values(kept) or self._stored.empty
        return self._fitted[value]

    def store(self, conn: Connection) -> list[int]:
        """Rewrite the values that change, each new value once; whose each of them was."""
        stored = self._stored
        owners: list[int] = []
        becoming: dict[str | None, list[int]] = {}
        rows = conn.execute(select(stored.row_id, stored.owner, stored.values).where(self._chosen))
        for row_id, owner, before in rows:
            after = self._fit(before)
            if after != before:
                becoming.setdefault(after, []).append(row_id)
                owners.append(owner)
        if becoming:
            conn.execute(
                stored.change.where(in_list(stored.row_id, bindparam("rows"))).values(
                    {stored.values: bindparam("fitted")}
                ),
                [{"rows": as_list(ids), "fitted": value} for value, ids in becoming.items()],
            )
        return owners
