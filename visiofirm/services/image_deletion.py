"""Removing images: their rows, then every file kept for them."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import delete, select

from visiofirm.db.engine import after_commit, among, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image
from visiofirm.storage import removed, thumbnail_path

logger = logging.getLogger(__name__)


def delete_images(repo: ProjectRepository, image_ids: Sequence[int]) -> list[str]:
    """Delete these images, all or none; returns the file names of those the project had.

    Annotations, comments and the rest cascade. The files go once the rows are
    gone for good, and one that cannot be removed is logged: the image is
    deleted whatever the disk says.
    """
    with transaction() as conn:
        lock_rows(conn, image.c.id, image_ids)
        owned = (among(image.c.id, image_ids), image.c.project_id == repo.project_id)
        found = [(int(i), Path(p)) for i, p in conn.execute(select(image.c.id, image.c.path).where(*owned))]
        conn.execute(delete(image).where(*owned))
    after_commit(lambda: _remove_files(repo, found))
    return [path.name for _, path in found]


def _remove_files(repo: ProjectRepository, images: Sequence[tuple[int, Path]]) -> None:
    from visiofirm.services.depth import depth_path
    from visiofirm.services.scenes import converted_path, failure_path

    for image_id, path in images:
        try:
            path.unlink(missing_ok=True)
            removed(path)
            # The depth_map row cascades; the PNG beside it does not.
            for kept in (
                depth_path(repo, image_id),
                converted_path(repo, image_id),
                failure_path(repo, image_id),
                thumbnail_path(repo, image_id),
            ):
                kept.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 - a plugin's storage may fail in ways of its own
            logger.exception("Deleted image %s but not all its files (%s)", image_id, path)
