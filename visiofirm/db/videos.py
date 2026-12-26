"""The videos of a project and their frames, each of which is an image row of its own."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict

from sqlalchemy import Connection, Row, select, update
from sqlalchemy.sql import ColumnElement

from visiofirm.core.frame_address import frame_address
from visiofirm.db.engine import (
    among,
    connection,
    count_rows,
    insert_ignore,
    locked,
    transaction,
    write_if_free,
)
from visiofirm.db.filters.tree import Rule
from visiofirm.db.records import VideoTimes
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, frame, image, video
from visiofirm.domain import Annotation, FrameRecord, VideoRecord
from visiofirm.domain.annotations import Cell
from visiofirm.errors import NotFound

# Without the times, which can be many: :meth:`Videos.times` reads those.
_TIMES = (video.c.frame_times, video.c.picture_times, video.c.begins_at)
_OF_RECORD = [column for column in video.c if column.name not in {times.name for times in _TIMES}]


class Videos:
    """A project's videos.

    A frame is addressed by the virtual path ``<video>#<n>``, so it is a row among the images rather than a
    picture on the disk.
    """

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        self._owned = video.c.project_id == scope.project_id

    def add(
        self, record: VideoRecord, times: Sequence[float] | None = None, begins_at: float | None = None
    ) -> int | None:
        """The id of the video added; None when the project has one at this path.

        ``times`` are the seconds of each picture where the rate varies, and none where it tells them; without
        them the video is not measured yet. ``begins_at`` is when its first whole picture is shown.
        """
        row = {
            **asdict(record),
            "project_id": self._scope.project_id,
            "frame_times": list(times) if times else None,
            "picture_times": [] if times is not None and not times else None,
            "begins_at": begins_at,
        }
        del row["video_id"]
        with transaction() as conn:
            added = conn.execute(insert_ignore(conn, video).returning(video.c.id), row).scalar_one_or_none()
            if added is not None:
                self._scope.refresh_columns(conn, video_ids=[added])
            return added

    # ------------------------------------------------------------------ read
    def all(self) -> list[VideoRecord]:
        return self._where()

    def annotated(self) -> list[VideoRecord]:
        """Videos having at least one frame with human work."""
        human = (
            select(frame.c.id)
            .select_from(frame.join(annotation, annotation.c.image_id == frame.c.image_id))
            .where(frame.c.video_id == video.c.id, annotation.c.confidence.is_(None))
            .exists()
        )
        return self._where(human)

    def matching(self, rules: Sequence[Rule]) -> list[VideoRecord]:
        """The videos that every rule keeps, in the order they were added."""
        conditions = [rule.condition(self._scope) for rule in rules]
        return self._where(*(condition for condition in conditions if condition is not None))

    def _where(self, *conditions: ColumnElement[bool]) -> list[VideoRecord]:
        statement = select(*_OF_RECORD).where(self._owned, *conditions).order_by(video.c.id)
        with connection() as conn:
            return [_video(row) for row in conn.execute(statement)]

    def get(self, video_id: int) -> VideoRecord:
        with connection() as conn:
            row = conn.execute(select(*_OF_RECORD).where(video.c.id == video_id, self._owned)).first()
        if row is None:
            raise NotFound("Video not found", video_id=video_id)
        return _video(row)

    def times(self, video_id: int) -> VideoTimes:
        with connection() as conn:
            row = conn.execute(select(*_TIMES).where(video.c.id == video_id, self._owned)).first()
        if row is None:
            raise NotFound("Video not found", video_id=video_id)
        frames: list[float] = row.frame_times or []
        return VideoTimes(frames, frames or row.picture_times, row.begins_at)

    def keep_picture_times(self, video_id: int, times: Sequence[float]) -> None:
        """Store what was measured, for the next time. Nobody waits for it: it can be measured again."""
        self._keep(video_id, "picture_times", list(times))

    def keep_beginning(self, video_id: int, seconds: float) -> None:
        """As :meth:`keep_picture_times`, when the first whole picture is shown."""
        self._keep(video_id, "begins_at", seconds)

    def _keep(self, video_id: int, column: str, measured: list[float] | float) -> None:
        free = select(video.c.id).where(video.c.id == video_id, self._owned).with_for_update(skip_locked=True)
        write_if_free(
            update(video).where(video.c.id.in_(free), video.c[column].is_(None)).values({column: measured})
        )

    def of_image(self, image_id: int) -> int | None:
        """The video whose frame this image row is, or None for a plain image."""
        with connection() as conn:
            return conn.execute(
                select(frame.c.video_id)
                .join(video, video.c.id == frame.c.video_id)
                .where(frame.c.image_id == image_id, self._owned)
            ).scalar_one_or_none()

    def of_images(self, image_ids: Collection[int]) -> dict[int, int]:
        """The video of each of these images that is a frame of one."""
        statement = (
            select(frame.c.image_id, frame.c.video_id)
            .select_from(frame.join(video, video.c.id == frame.c.video_id))
            .where(among(frame.c.image_id, image_ids), self._owned)
        )
        with connection() as conn:
            return {image_id: video_id for image_id, video_id in conn.execute(statement)}

    # ---------------------------------------------------------------- frames
    def images_of(self, video_id: int, frame_numbers: Collection[int]) -> dict[int, int]:
        """The image of each of these frames that the video has."""
        of_video = frame.c.video_id == video_id, among(frame.c.frame_number, frame_numbers)
        statement = select(frame.c.frame_number, frame.c.image_id).where(*of_video)
        with connection() as conn:
            return {number: image_id for number, image_id in conn.execute(statement)}

    def register_frames(self, video_id: int, *, target_fps: float = 5.0) -> int:
        """Create the image and frame rows for every frame of a video; how many frames were new.

        ``NotFound`` when the video or the project was deleted meanwhile; a deletion that comes later waits.
        """
        record = self.get(video_id)
        if record.frame_count <= 0:
            return 0
        step = max(1, round(record.fps / target_fps)) if 0 < target_fps < record.fps else 1
        owned = frame.c.video_id == video_id
        with self._scope.changing() as conn:
            before = count_rows(conn, frame, owned)
            self._register(conn, record, {n: n % step == 0 for n in range(record.frame_count)})
            return count_rows(conn, frame, owned) - before

    def frame_image_id(self, video_id: int, frame_number: int) -> int:
        """Image id for one frame, creating the rows if the frame is new; as :meth:`register_frames` does."""
        return self.images_for(video_id, [frame_number])[frame_number]

    def images_for(self, video_id: int, frame_numbers: Collection[int]) -> dict[int, int]:
        """The same for each of these frames."""
        record = self.get(video_id)
        known = self.images_of(video_id, frame_numbers)
        new = sorted(set(frame_numbers) - known.keys())
        if not new:
            return known
        with self._scope.changing() as conn:
            self._register(conn, record, dict.fromkeys(new, False))
            return known | self.images_of(video_id, new)

    def _register(self, conn: Connection, record: VideoRecord, subsampled: Mapping[int, bool]) -> None:
        """Create the rows of these frames that are not there. The project is held."""
        paths = {frame_address(record.path, n): n for n in subsampled}
        self._add_images(conn, record, list(paths))
        self._hold(conn, record.video_id)
        of_project = image.c.project_id == self._scope.project_id
        found = conn.execute(select(image.c.id, image.c.path).where(of_project, among(image.c.path, paths)))
        rows = [
            {
                "video_id": record.video_id,
                "image_id": image_id,
                "frame_number": (n := paths[path]),
                "subsampled": subsampled[n],
                "timestamp": record.timestamp_of(n),
            }
            for image_id, path in found
        ]
        conn.execute(insert_ignore(conn, frame), rows)

    def _hold(self, conn: Connection, video_id: int) -> None:
        """Keep the video until the transaction ends."""
        if not locked(conn, select(video.c.id).where(video.c.id == video_id, self._owned)):
            raise NotFound("Video not found", video_id=video_id)

    def _add_images(self, conn: Connection, record: VideoRecord, paths: Sequence[str]) -> None:
        size = {"width": record.width, "height": record.height}
        rows = [{"project_id": self._scope.project_id, "path": path, **size} for path in paths]
        conn.execute(insert_ignore(conn, image), rows)

    def frames(self, video_id: int) -> list[FrameRecord]:
        return self._frames(frame.c.video_id == video_id)

    def annotated_frames(self, video_id: int) -> list[FrameRecord]:
        """Frames of a video that carry human annotations."""
        human = (
            select(annotation.c.id)
            .where(annotation.c.image_id == frame.c.image_id, annotation.c.confidence.is_(None))
            .exists()
        )
        return self._frames(frame.c.video_id == video_id, human)

    def _frames(self, *conditions: ColumnElement[bool]) -> list[FrameRecord]:
        statement = select(frame).where(*conditions).order_by(frame.c.frame_number)
        with connection() as conn:
            return [_frame(row) for row in conn.execute(statement)]

    def annotations(self, video_id: int) -> dict[int, list[Annotation]]:
        """Every annotation of a video, keyed by frame number."""
        return {number: list(map(Annotation.from_row, rows)) for number, rows in self.rows(video_id).items()}

    def rows(self, video_id: int) -> dict[int, list[dict[str, Cell]]]:
        """The same as plain values, as :meth:`Annotations.rows` has those of an image."""
        statement = (
            select(frame.c.frame_number, annotation)
            .select_from(frame.join(annotation, annotation.c.image_id == frame.c.image_id))
            .where(frame.c.video_id == video_id)
            .order_by(frame.c.frame_number, annotation.c.id)
        )
        grouped: dict[int, list[dict[str, Cell]]] = {}
        with connection() as conn:
            for row in conn.execute(statement):
                grouped.setdefault(row.frame_number, []).append(row._asdict())
        return grouped


def _video(row: Row[tuple[object, ...]]) -> VideoRecord:
    return VideoRecord(
        row.id, row.path, row.name, row.duration, row.fps, row.frame_count, row.width, row.height
    )


def _frame(row: Row[tuple[object, ...]]) -> FrameRecord:
    return FrameRecord(
        row.id, row.video_id, row.image_id, row.frame_number, bool(row.subsampled), row.timestamp
    )
