"""Removing images: their rows, then every file kept for them."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path

from visiofirm import events
from visiofirm.db.engine import after_commit
from visiofirm.db.media import recorded
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.storage import require_open, take_out, thumbnail_path

logger = logging.getLogger(__name__)


def delete_images(repo: ProjectRepository, image_ids: Sequence[int]) -> list[str]:
    """Delete these images, all or none; returns the file names of those the project had.

    Annotations, comments and the rest cascade. The files go once the rows are
    gone for good, and one that cannot be removed is logged: the image is
    deleted whatever the disk says. StorageUnavailable, and all stay, where the object storage is known not to work.
    """
    require_open()
    found = {image_id: Path(path) for image_id, path in repo.images.delete(image_ids).items()}
    after_commit(lambda: _remove_files(repo, found))
    return [path.name for path in found.values()]


def remove_images(repo: ProjectRepository, filenames: list[str]) -> int:
    """Remove images from disk and the database; their annotations cascade."""
    names = delete_images(repo, [i.image_id for i in images_named(repo, filenames)])
    events.emit("images.deleted", project_id=repo.project_id, count=len(names), images=names[:100])
    return len(names)


def images_named(repo: ProjectRepository, filenames: list[str]) -> list[ImageRecord]:
    return [image for f in filenames if (image := repo.images.find(repo.images.path(f)))]


def _remove_files(repo: ProjectRepository, images: Mapping[int, Path]) -> None:
    from visiofirm.services.depth.maps import depth_path
    from visiofirm.services.scenes.stored import converted_path, failure_path

    # Its name is free since the row is gone, and may have been given to another file. Or another project names it.
    kept_files = {Path(path) for path in recorded(None, {str(path) for path in images.values()})}
    # Paths are recorded whole: in a copied data folder they lead to the pictures it was copied from.
    root = repo.root.resolve()
    elsewhere = {path for path in images.values() if not path.parent.resolve().is_relative_to(root)}
    if elsewhere:
        logger.warning("Left %s files outside %s, the first: %s", len(elsewhere), root, min(elsewhere))
    kept_files |= elsewhere
    for image_id, path in images.items():
        try:
            if path not in kept_files:
                path.unlink(missing_ok=True)
            # The depth_map row cascades; the PNG beside it does not.
            for kept in (
                depth_path(repo, image_id),
                converted_path(repo, image_id),
                failure_path(repo, image_id),
                thumbnail_path(repo, image_id),
            ):
                kept.unlink(missing_ok=True)
        except OSError:
            logger.exception("Deleted image %s but not all its files (%s)", image_id, path)
    gone = {str(path) for path in images.values() if path not in kept_files}
    try:
        for name, reason in take_out(repo.root, gone).items():
            logger.error("The object storage did not delete %s: %s", name, reason)
    except Exception:  # the images are deleted all the same
        logger.exception("Deleted images, but not their files in the object storage: %s", sorted(gone))
