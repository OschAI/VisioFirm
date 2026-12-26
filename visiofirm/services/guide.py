"""The labelling guide: a project's rulebook, versioned, and who has read which version.

Each change is a new version, so the editor can show the guide again to
everyone who acknowledged an older one.
"""

from __future__ import annotations

from visiofirm import events
from visiofirm.accounts.access import authorise_project, must_read_guide
from visiofirm.core.actor import current as current_actor
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.schemas.assists import GuideOut


def read(repo: ProjectRepository, user_id: int) -> GuideOut:
    """The guide, its version, and whether this person has read it."""
    text = repo.project.guide()
    found = repo.project.guide_reading(user_id)
    if found is None:
        return GuideOut(guide=text)
    return GuideOut(
        guide=text,
        version=found.version,
        updated_at=found.updated_at.isoformat(),
        updated_by=found.updated_by,
        acknowledged=found.acked_at is not None,
        acknowledged_at=found.acked_at.isoformat() if found.acked_at is not None else None,
        acknowledged_version=found.last_read,
        required=must_read_guide(repo.folder, user_id),
    )


def write(repo: ProjectRepository, user_id: int, text: str) -> GuideOut:
    """Replace the guide. Its author has read it; everyone else is asked to again."""
    # The guide is the project's rulebook: the same permission as a class edit.
    authorise_project(repo.folder, user_id, write=True, action="admin")
    if text != repo.project.guide():
        version = repo.project.set_guide(text, user_id)
        if not current_actor().is_agent:
            repo.project.acknowledge_guide(user_id, version)
        events.emit("guide.updated", project_id=repo.project_id, length=len(text), body=text)
    return read(repo, user_id)


def acknowledge(repo: ProjectRepository, user_id: int, version: int | None = None) -> GuideOut:
    """Record that this person read the guide: ``version`` is the one they saw, refused when it changed since."""
    current = read(repo, user_id)
    if current.version is None or not current.guide.strip():
        raise ValidationFailed("This project has no labelling guide yet", project=repo.folder)
    if version is not None and version != current.version:
        raise Conflict(
            "The guide changed since you opened it; read it again", version=version, current=current.version
        )
    if not current.acknowledged:
        repo.project.acknowledge_guide(user_id, current.version)
    return read(repo, user_id)
