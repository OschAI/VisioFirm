"""Questions about an image or one of its objects, for a person to answer."""

from __future__ import annotations

from pydantic import JsonValue

from visiofirm import events
from visiofirm.core.actor import current as current_actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed


def as_reason(text: str) -> str:
    """What a flag says for a text, which may be empty."""
    return text.strip()[:2000] or "Needs review"


def flag(
    repo: ProjectRepository, image_id: int, reason: str, annotation_id: int | None = None
) -> dict[str, JsonValue]:
    who = current_actor()
    with repo.project_scope.holding([image_id]):
        repo.images.get(image_id)
        if annotation_id is not None and repo.annotations.get(annotation_id).image_id != image_id:
            raise ValidationFailed("That annotation is on another image", annotation_id=annotation_id)
        flag_id = repo.flags.add(
            image_id, annotation_id, as_reason(reason), origin=who.origin, user_id=who.user_id
        )
    events.emit(
        "flag.raised", project_id=repo.project_id, target=str(image_id), reason=reason, flag_id=flag_id
    )
    return repo.flags.get(flag_id)


def resolve_flag(repo: ProjectRepository, flag_id: int, resolution: str = "") -> dict[str, JsonValue]:
    repo.flags.get(flag_id)
    repo.flags.resolve(flag_id, resolution, user_id=current_actor().user_id)
    events.emit("flag.resolved", project_id=repo.project_id, target=str(flag_id))
    return repo.flags.get(flag_id)
