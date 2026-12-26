"""The tracks of a project's videos: one object's identity across frames, its class and its own values.

A save links objects to tracks, a change of a track goes over the objects linked to it: both hold the images
first, then the tracks in the order of their ids, and read a track only then.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import Row, delete, exists, insert, select, update
from sqlalchemy.sql import ColumnElement

from visiofirm.core.fields import dump_values, load_values
from visiofirm.db.annotation_scope import images_of
from visiofirm.db.engine import (
    among,
    atomic,
    connection,
    insert_ignore,
    lock_rows,
    lock_selected,
    locked,
    transaction,
)
from visiofirm.db.records import TrackFrameRow
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, frame, image, project_task, video, video_track
from visiofirm.db.videos import Videos
from visiofirm.domain import VideoTrack
from visiofirm.errors import NotFound, ValidationFailed


class Tracks:
    """The tracks of a project, whatever task is bound."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    # ------------------------------------------------------------------ read
    def of_video(self, video_id: int) -> list[VideoTrack]:
        """A video's tracks, oldest first."""
        Videos(self._scope).get(video_id)
        statement = select(video_track).where(video_track.c.video_id == video_id).order_by(video_track.c.id)
        with connection() as conn:
            return [_track(row) for row in conn.execute(statement)]

    def get(self, track_id: int) -> VideoTrack:
        statement = (
            select(video_track)
            .join(video, video.c.id == video_track.c.video_id)
            .where(video_track.c.id == track_id, video.c.project_id == self._scope.project_id)
        )
        with connection() as conn:
            row = conn.execute(statement).first()
        if row is None:
            raise NotFound("Track not found", track_id=track_id)
        return _track(row)

    def frame_rows(self, track_id: int) -> list[TrackFrameRow]:
        """Every annotation of a track with its frame number, in frame order."""
        self.get(track_id)
        statement = (
            select(
                annotation.c.id,
                annotation.c.image_id,
                frame.c.frame_number,
                annotation.c.confidence.is_not(None),
                annotation.c.attributes,
                project_task.c.archived_at.is_not(None),
            )
            .select_from(annotation.join(frame, frame.c.image_id == annotation.c.image_id))
            .outerjoin(project_task, project_task.c.id == annotation.c.task_id)
            .where(annotation.c.track_id == track_id)
            .order_by(frame.c.frame_number, annotation.c.id)
        )
        with connection() as conn:
            return [TrackFrameRow(*row) for row in conn.execute(statement)]

    def those_there(self, track_ids: Collection[int]) -> dict[int, VideoTrack]:
        """Those of these tracks that the project has."""
        if not track_ids:
            return {}
        with connection() as conn:
            rows = conn.execute(select(video_track).where(self._these(track_ids)))
            return {track.track_id: track for track in map(_track, rows)}

    # ---------------------------------------------------------- before a write
    def hold(self, track_ids: Iterable[int | None]) -> dict[int, VideoTrack]:
        """These tracks as they are until the caller's transaction ends; refused if one is gone.

        The images whose objects are linked to them, or are about to be, are held before.
        """
        wanted = {track_id for track_id in track_ids if track_id is not None}
        if not wanted:
            return {}
        with connection() as conn:
            these = select(video_track.c.id).where(self._these(wanted))
            lock_selected(conn, these.order_by(video_track.c.id))
        held = self.those_there(wanted)
        if gone := sorted(wanted - held.keys()):
            raise NotFound("Track not found", track_id=gone[0])
        return held

    def hold_frames(self, track_ids: Collection[int]) -> None:
        """Keep others from saving any frame of these tracks' videos until the caller's transaction ends."""
        videos = select(video_track.c.video_id).where(self._these(track_ids))
        frames = select(frame.c.image_id).where(frame.c.video_id.in_(videos))
        owned = self._scope.owned_image_ids().where(image.c.id.in_(frames))
        with connection() as conn:
            lock_selected(conn, owned.order_by(image.c.id))

    @contextmanager
    def changing(self, track_ids: Collection[int], *, objects: bool) -> Iterator[dict[int, VideoTrack]]:
        """One transaction that has these tracks before it reads them, and with ``objects`` can change theirs.

        Then it has every frame of the video first: a save may give a track an object on any of them until the
        track is held, and that frame could no longer be waited for in order.
        """
        with atomic():
            if objects:
                self.hold_frames(track_ids)
            yield self.hold(track_ids)

    def _these(self, track_ids: Collection[int]) -> ColumnElement[bool]:
        videos = select(video.c.id).where(video.c.project_id == self._scope.project_id)
        return among(video_track.c.id, track_ids) & video_track.c.video_id.in_(videos)

    def _linked(self, track_ids: Collection[int]) -> tuple[ColumnElement[bool], ...]:
        return among(annotation.c.track_id, track_ids), self._scope.owned()

    # ----------------------------------------------------------------- write
    def create(
        self, video_id: int, label: str, *, attributes: str | None = None, created_by: int | None = None
    ) -> VideoTrack:
        values = {"video_id": video_id, "label": label, "attributes": attributes, "created_by": created_by}
        with atomic(), transaction() as conn:
            lock_rows(conn, video.c.id, [video_id])
            Videos(self._scope).get(video_id)
            added = insert(video_track).values(**values).returning(video_track.c.id)
            track_id = conn.execute(added).scalar_one()
        return self.get(track_id)

    def bring_back(self, named: Mapping[int, tuple[int, str]]) -> tuple[dict[int, VideoTrack], list[int]]:
        """These tracks, held, and which of them were gone: they are there again, with their id, video and class.

        What else they had is not known any more. An id that a track of another project has is left out: before
        0026_commit_home one could be given twice.
        """
        if not named:
            return {}, []
        rows = [{"id": track_id, "video_id": of, "label": label} for track_id, (of, label) in named.items()]
        with transaction() as conn:
            made = insert_ignore(conn, video_track).returning(video_track.c.id)
            new = sorted(conn.execute(made, rows).scalars())
            theirs = select(video_track.c.id).where(self._these(named))
            return self.hold(conn.execute(theirs).scalars()), new

    def on_images(self, image_ids: Collection[int]) -> set[int]:
        """The tracks that have an object on these images."""
        linked = select(annotation.c.track_id).where(
            among(annotation.c.image_id, image_ids), annotation.c.track_id.is_not(None), self._scope.owned()
        )
        with connection() as conn:
            return set(conn.execute(linked.distinct()).scalars())

    def hold_imported_on(self, image_ids: Collection[int]) -> list[int]:
        """The tracks without a maker that have an object on these images which no person saved, held.

        The images are held before, and the project's tasks only after.
        A track loses its maker's name with their account; an object keeps the number of who saved it.
        """
        theirs = (
            select(annotation.c.track_id)
            .join(video_track, video_track.c.id == annotation.c.track_id)
            .where(
                among(annotation.c.image_id, image_ids),
                self._scope.owned(),
                video_track.c.created_by.is_(None),
                annotation.c.user_id.is_(None),
            )
        )
        with connection() as conn:
            return locked(
                conn, select(video_track.c.id).where(video_track.c.id.in_(theirs)).order_by(video_track.c.id)
            )

    def delete_unused(self, track_ids: Collection[int]) -> None:
        """Delete those of these tracks that have no object left. They are held, and so are their images."""
        if not track_ids:
            return
        unused = self._these(track_ids) & ~exists().where(annotation.c.track_id == video_track.c.id)
        with transaction() as conn:
            conn.execute(delete(video_track).where(unused))

    def relabel(self, track: VideoTrack, label: str) -> None:
        """Give a track and every object of it another class, in the caller's :meth:`changing`.

        An object that a save linked while this waited for the track is found too: that save is over.
        """
        with transaction() as conn:
            conn.execute(update(video_track).where(video_track.c.id == track.track_id).values(label=label))
            conn.execute(update(annotation).where(*self._linked([track.track_id])).values(label=label))
            self._scope.refresh_columns(conn, video_ids=[track.video_id])

    def set_attributes(self, track_id: int, attributes: str | None) -> None:
        """Store a track's own values, once :meth:`hold` or :meth:`changing` has it."""
        with transaction() as conn:
            conn.execute(
                update(video_track).where(video_track.c.id == track_id).values(attributes=attributes)
            )

    def move(self, annotation_ids: Collection[int], track_id: int) -> None:
        """Put these objects on another track. Both are held, and so are the images."""
        with transaction() as conn:
            these = among(annotation.c.id, annotation_ids), self._scope.owned()
            conn.execute(update(annotation).where(*these).values(track_id=track_id))

    def merge(self, source_id: int, target_id: int) -> int:
        """:meth:`join` two tracks that nobody holds yet."""
        with self.changing([source_id, target_id], objects=True) as held:
            return self.join(held[source_id], held[target_id])

    def join(self, source: VideoTrack, target: VideoTrack) -> int:
        """Move every annotation of ``source`` onto ``target`` and delete it, in the caller's :meth:`changing`.

        Per-track values the target does not set are carried over from the source.
        """
        ids = [source.track_id, target.track_id]
        if source.label != target.label:
            raise ValidationFailed("These tracks belong to two classes", track_ids=ids, label=target.label)
        with transaction() as conn:
            linked = update(annotation).where(*self._linked([source.track_id]))
            moved = conn.execute(linked.values(track_id=target.track_id)).rowcount
            merged = {**load_values(source.attributes), **load_values(target.attributes)}
            if merged != load_values(target.attributes):
                self.set_attributes(target.track_id, dump_values(merged))
            conn.execute(delete(video_track).where(video_track.c.id == source.track_id))
        return moved

    def link(self, annotation_id: int, track_id: int) -> None:
        """Make an annotation one of a track's objects, unless it is of another class by now."""
        chosen = annotation.c.id == annotation_id
        with atomic(), transaction() as conn:
            self._scope.hold_images(conn, images_of(conn, [chosen]))
            track = self.hold([track_id])[track_id]
            same = chosen & (annotation.c.label == track.label) & self._scope.owned()
            conn.execute(update(annotation).where(same).values(track_id=track_id))


def _track(row: Row[tuple[object, ...]]) -> VideoTrack:
    created = row.created_at
    return VideoTrack(
        track_id=row.id,
        video_id=row.video_id,
        label=row.label,
        attributes=row.attributes,
        created_by=row.created_by,
        created_at=created.isoformat() if isinstance(created, datetime) else str(created or ""),
    )
