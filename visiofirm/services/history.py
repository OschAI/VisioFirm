"""The log of an image's saves: one row per change of its final annotation or of a person's own set.

Written by every service that changes annotations, the bulk ones too;
``annotation_sets.history`` reads it under the blind-mode rule, for the
editor's history panel. Writing or discarding predictions changes no
annotation. A change of the schema (a class renamed, an attribute removed, a
task archived) is in the project's schema versions, not here.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import insert

from visiofirm.actor import current as current_actor
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import annotation_save
from visiofirm.schemas import SaveAction

# How many images or sets one query and one insert name at most.
_CHUNK = 1000


def record(repo: ProjectRepository, image_id: int, action: SaveAction, objects: int, *, set_id: int) -> None:
    """Log a save of a person's set by the current actor."""
    _write(repo, [(image_id, set_id, objects)], action)


def record_many(
    repo: ProjectRepository,
    image_ids: Iterable[int | None],
    action: SaveAction,
    *,
    set_ids: Sequence[int] = (),
) -> None:
    """
    Log one change of some images' final annotations and of some sets, with how many objects each has now.

    A video is saved frame by frame, so its frames keep no log.
    """
    ids = sorted({image_id for image_id in image_ids if image_id is not None})
    if repo.setup_type.is_video:
        return
    for start in range(0, len(ids), _CHUNK):
        counts = repo.object_counts(ids[start : start + _CHUNK])
        _write(repo, [(image_id, None, objects) for image_id, objects in counts.items()], action)
    for start in range(0, len(set_ids), _CHUNK):
        sets = repo.annotation_sets_by_id(set_ids[start : start + _CHUNK])
        _write(repo, [(held.image_id, held.set_id, held.objects) for held in sets], action)


def _write(repo: ProjectRepository, saves: Iterable[tuple[int, int | None, int]], action: SaveAction) -> None:
    """One row per ``(image, set or None for the final annotation, objects)``."""
    who = current_actor()
    rows = [
        {
            "image_id": image_id,
            "set_id": set_id,
            "user_id": who.user_id,
            "origin": who.origin,
            "action": action,
            "objects": objects,
        }
        for image_id, set_id, objects in saves
    ]
    if rows and not repo.setup_type.is_video:
        with transaction() as conn:
            conn.execute(insert(annotation_save), rows)
