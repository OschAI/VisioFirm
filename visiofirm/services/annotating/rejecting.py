"""Who may turn suggestions down or delete annotations: on one image whoever annotates it, on several a reviewer."""

from __future__ import annotations

from collections.abc import Collection

from visiofirm.accounts.access import require_right_to_change
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import AuthorizationFailed


def require_right(
    repo: ProjectRepository,
    losing: Collection[int | None],
    *,
    otherwise: str,
    what: str = "reject the suggestions",
) -> bool:
    """Refuse a change that takes the suggestions or annotations of these images away, before it takes any.

    What counts is what would go, whatever was asked for. The frames of one video count as one image.
    ``otherwise`` tells what whoever is refused can do. Returns whether it took the right to review.
    """
    images = {image_id for image_id in losing if image_id is not None}
    if len(images) < 2:
        return False
    videos = repo.videos.of_images(images)
    places = len(images - videos.keys()) + len(set(videos.values()))
    if places < 2:
        return False
    try:
        require_right_to_change(repo.folder, "review")
    except AuthorizationFailed as exc:
        where = "images and videos" if videos else "images"
        raise AuthorizationFailed(
            f"This would {what} on {places} {where}, which needs the review permission. "
            f"{otherwise}, or ask a reviewer",
            images=places,
            reason=exc.detail,
        ) from exc
    return True
