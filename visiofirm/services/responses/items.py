"""The item an answer is of: an image, or in a video project a video, and whose answer it is."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from pydantic import JsonValue

from visiofirm.db.columns.items import ItemKind
from visiofirm.db.engine import connection
from visiofirm.db.item_meta import stored_meta
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed


class ItemRef(NamedTuple):
    kind: ItemKind
    item_id: int
    name: str
    meta: dict[str, JsonValue]
    fps: float  # 0 of an image


def item_kind(repo: ProjectRepository) -> ItemKind:
    return "video" if repo.setup_type.media == "video" else "image"


def item_ref(repo: ProjectRepository, item_id: int) -> ItemRef:
    """Resolve the project's item id (video id on video projects, image id otherwise)."""
    kind = item_kind(repo)
    if kind == "video":
        video = repo.videos.get(item_id)
        name, fps = video.name, float(video.fps or 0.0)
    else:
        name, fps = Path(repo.images.get(item_id).path).name, 0.0
    with connection() as conn:
        meta = stored_meta(conn, kind, item_id)
    return ItemRef(kind, item_id, name, meta or {}, fps)


def check_set(
    repo: ProjectRepository, item: ItemRef, set_id: int, *, user_id: int | None = None, write: bool = False
) -> None:
    """Refuse a set of another item, one of another person to write, and one that is hidden to read."""
    if set_id == 0:
        return
    if item.kind != "image":
        raise ValidationFailed("Video responses have one answer per video (set=final)", set_id=set_id)
    record = repo.sets.get(set_id)
    if record.image_id != item.item_id:
        raise NotFound("Annotation set not found for this item", set_id=set_id)
    if user_id is None:
        return
    if write and record.owner_id != user_id:
        raise AuthorizationFailed("Only its annotator can change an annotation set", set_id=set_id)
    if not write:
        from visiofirm.services import annotation_sets

        sets = annotation_sets.list_sets(repo, item.item_id, user_id).sets
        if not any(listed.id == set_id and not listed.hidden for listed in sets):
            raise NotFound("Annotation set not found for this item", set_id=set_id)
