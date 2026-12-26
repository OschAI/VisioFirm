"""The active seconds the editor reports for one image visit; idle gaps above a minute are removed in the browser."""

from __future__ import annotations

from datetime import UTC, datetime

from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.analytics import TimeRecorded


def log_time(
    repo: ProjectRepository,
    filename: str,
    user_id: int,
    seconds: float,
    *,
    started_at: datetime | None = None,
) -> TimeRecorded:
    """Store one image visit's active seconds and return the person's total on it."""
    record = repo.images.find(repo.images.path(filename))
    if record is None:
        raise NotFound("Image not found in project", image=filename)
    recorded = round(seconds, 2)
    if recorded <= 0:
        raise ValidationFailed("Time must be positive", seconds=seconds)
    moment = started_at or datetime.now(UTC)
    with repo.project_scope.holding([record.image_id]):
        repo.images.get(record.image_id)  # it may be gone by now
        total = repo.activity.add_time(record.image_id, user_id, recorded, moment)
    return TimeRecorded(image=filename, recorded=recorded, total=round(total, 2))
