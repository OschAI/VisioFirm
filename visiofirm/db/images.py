"""The images of a project: added, found by name, path or id, and what is said of each as a whole."""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from datetime import datetime
from pathlib import Path

from sqlalchemy import Connection, delete, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement

from visiofirm.db.engine import among, atomic, connection, insert_ignore, lock_rows, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, annotation, image
from visiofirm.domain import ImageRecord, Stage
from visiofirm.errors import NotFound


def image_record(row: RowMapping) -> ImageRecord:
    return ImageRecord(row["id"], row["path"], row["width"], row["height"])


class Images:
    """A project's images, whatever task is bound but for :meth:`annotated`."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        self._owned = image.c.project_id == scope.project_id

    def add(self, entries: Sequence[tuple[str, int, int]]) -> set[str]:
        """Insert ``(path, width, height)`` rows, ignoring ones already present.

        Returns the paths that this call added: of two callers with one path, only one gets it. Images
        are added with :func:`visiofirm.services.media.placing.add_images`, which stores their files too.
        """
        if not entries:
            return set()
        rows = [
            {"project_id": self._scope.project_id, "path": path, "width": width, "height": height}
            for path, width, height in entries
        ]
        with self._scope.changing() as conn:  # two uploads of the same files take turns, whatever their order
            added = conn.execute(insert_ignore(conn, image).returning(image.c.id, image.c.path), rows).all()
            if added:
                self._scope.refresh_columns(conn, [row.id for row in added])
        return {row.path for row in added}

    def delete(self, image_ids: Collection[int]) -> dict[int, str]:
        """Remove these, all or none, and what hangs on them; the paths of those the project had, by id.

        The files are the caller's: :func:`visiofirm.services.media.deletion.delete_images` takes them too.
        """
        these = (among(image.c.id, image_ids), self._owned)
        with transaction() as conn:
            lock_rows(conn, image.c.id, image_ids)
            rows = conn.execute(select(image.c.id, image.c.path).where(*these))
            found = {image_id: path for image_id, path in rows}
            conn.execute(delete(image).where(*these))
        return found

    # ------------------------------------------------------------------ finding
    def path(self, filename: str) -> str:
        """The stored path of one of the project's images, as the import records it.

        Only the name's last component is used, so no filename leaves the folder.
        """
        if "\0" in filename:  # no file system takes it
            raise NotFound("Image not found in project", project=self._scope.root.name)
        return str((self._scope.root / "images" / Path(filename).name).resolve())

    def all(self) -> list[ImageRecord]:
        return self._where()

    def by_path(self) -> dict[str, ImageRecord]:
        """Every image keyed by absolute path, for bulk lookups."""
        return {record.path: record for record in self.all()}

    def annotated(self) -> list[ImageRecord]:
        """Images carrying at least one human annotation, in stable id order.

        With :meth:`finished_empty`, what an export has unless it is asked for more.
        """
        human = (
            select(annotation.c.id)
            .where(
                annotation.c.image_id == image.c.id,
                annotation.c.confidence.is_(None),
                self._scope.in_scope(annotation),
            )
            .exists()
        )
        return self._where(human)

    def finished_empty(self) -> list[ImageRecord]:
        """Images approved or done with nothing on them in any task: somebody looked, and there is nothing."""
        drawn = (
            select(annotation.c.id)
            .where(annotation.c.image_id == image.c.id, annotation.c.confidence.is_(None))
            .exists()
        )
        return self._where(~drawn, or_(image.c.reviewed_at.is_not(None), image.c.stage == "done"))

    def _where(self, *conditions: ColumnElement[bool]) -> list[ImageRecord]:
        statement = self._scope.images().where(*conditions).order_by(image.c.id)
        with connection() as conn:
            return [image_record(row) for row in conn.execute(statement).mappings()]

    def named(self, filename: str) -> ImageRecord:
        return self.at(self.path(filename))

    def at(self, path: str) -> ImageRecord:
        record = self.find(path)
        if record is None:
            raise NotFound("Image not found in project", project=self._scope.root.name, image=Path(path).name)
        return record

    def find(self, path: str) -> ImageRecord | None:
        """The image stored at ``path``, if the project has one."""
        with connection() as conn:
            row = conn.execute(self._scope.images().where(image.c.path == path)).mappings().first()
        return image_record(row) if row else None

    def get(self, image_id: int) -> ImageRecord:
        with connection() as conn:
            row = conn.execute(self._scope.images().where(image.c.id == image_id)).mappings().first()
        if row is None:
            raise NotFound("Image not found in project", image_id=image_id)
        return image_record(row)

    def ids_named(self, filenames: Sequence[str]) -> dict[str, int]:
        """The ids of the images with these filenames; unknown ones are left out."""
        paths = {self.path(name): Path(name).name for name in filenames}
        found: dict[str, int] = {}
        listed = list(paths)
        with connection() as conn:
            for start in range(0, len(listed), 500):
                some = image.c.path.in_(listed[start : start + 500])
                for row in conn.execute(select(image.c.id, image.c.path).where(self._owned, some)):
                    found[paths[row.path]] = row.id
        return found

    def filenames(self, ids: Collection[int | None]) -> dict[int, str]:
        """The file name of each of these images, by id."""
        known = [i for i in ids if i is not None]
        statement = select(image.c.id, image.c.path).where(self._owned, among(image.c.id, known))
        with connection() as conn:
            return {image_id: os.path.basename(path) for image_id, path in conn.execute(statement)}

    def paths(self, ids: Collection[int]) -> list[str]:
        """The paths of those of these images that are there, in the order they were added."""
        chosen = select(image.c.path).where(among(image.c.id, ids), self._owned).order_by(image.c.id)
        with connection() as conn:
            return list(conn.execute(chosen).scalars())

    def all_paths(self, conn: Connection) -> list[str]:
        """Of every image, in the order they were added."""
        chosen = select(image.c.id, image.c.path).where(self._owned).order_by(image.c.id)
        return [path for _image_id, path in conn.execute(chosen)]

    # -------------------------------------------------------- what is said of one
    def splits(self) -> dict[str, str]:
        """Absolute paths of images assigned a dataset split, mapped to that split."""
        statement = select(image.c.path, image.c.split).where(self._owned, image.c.split.is_not(None))
        with connection() as conn:
            return {str(path): str(split) for path, split in conn.execute(statement) if split}

    def deleted(self) -> list[str]:
        """No name: nothing is left of an image that was deleted, but in the versions made before."""
        return []

    def is_reviewed(self, image_id: int) -> bool:
        """Whether the image's annotation is approved."""
        return image_id in self.reviewed_among([image_id])

    def reviewed_among(self, image_ids: Collection[int]) -> set[int]:
        """Those of these images whose annotation is approved."""
        these = (among(image.c.id, image_ids), self._owned, image.c.reviewed_at.is_not(None))
        with connection() as conn:
            return set(conn.execute(select(image.c.id).where(*these)).scalars())

    def set_reviewed(self, image_ids: Collection[int], user_id: int | None, *, reviewed: bool = True) -> None:
        self._change(
            image_ids,
            reviewed_at=_now() if reviewed else None,
            reviewed_by=user_id if reviewed else None,
            updated_at=_now(),
        )

    def set_stage(self, image_ids: Collection[int], stage: Stage) -> None:
        self._change(image_ids, stage=stage, updated_at=_now())

    def set_split(self, image_ids: Collection[int], split: str | None) -> None:
        self._change(image_ids, split=split)

    def _change(self, image_ids: Collection[int], **values: datetime | str | int | None) -> None:
        with transaction() as conn:
            conn.execute(update(image).where(among(image.c.id, image_ids), self._owned).values(**values))

    def forget_agreement(self, image_ids: Collection[int]) -> None:
        """Nobody annotated these images on their own: there is nothing to agree on."""
        scored = or_(image.c.agreement.is_not(None), image.c.agreement_ai.is_not(None))
        with atomic(), connection() as conn:
            conn.execute(
                update(image)
                .where(among(image.c.id, image_ids), self._owned, scored)
                .values(agreement=None, agreement_ai=None, updated_at=_now())
            )

    def set_agreement(self, image_id: int, agreement: float | None, agreement_ai: float | None) -> None:
        """How far the people who annotated it on their own agree, and they and the model."""
        with transaction() as conn:
            conn.execute(
                update(image)
                .where(image.c.id == image_id, self._owned)
                .values(agreement=agreement, agreement_ai=agreement_ai, updated_at=_now())
            )
