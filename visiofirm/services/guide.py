"""The labelling guide: a project's rulebook, versioned, and who has read which version.

Each change is a new version, so the editor can show the guide again to
everyone who acknowledged an older one.
"""

from __future__ import annotations

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError

from visiofirm import events
from visiofirm.actor import current as current_actor
from visiofirm.api.deps import authorise_project
from visiofirm.db.engine import connection, transaction
from visiofirm.db.platform_tables import guide_ack, guide_version
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import as_utc, users
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.schemas import GuideOut


def read(repo: ProjectRepository, user_id: int) -> GuideOut:
    """The guide, its version, and whether this person has read it."""
    statement = (
        select(
            guide_version.c.version,
            guide_version.c.created_at,
            users.c.first_name,
            users.c.last_name,
            guide_ack.c.acked_at,
        )
        .outerjoin(users, users.c.id == guide_version.c.created_by)
        .outerjoin(
            guide_ack, (guide_ack.c.guide_version_id == guide_version.c.id) & (guide_ack.c.user_id == user_id)
        )
        .where(guide_version.c.project_id == repo.project_id)
        .order_by(guide_version.c.version.desc())
        .limit(1)
    )
    last_read = (
        select(func.max(guide_version.c.version))
        .join(guide_ack, guide_ack.c.guide_version_id == guide_version.c.id)
        .where(guide_version.c.project_id == repo.project_id, guide_ack.c.user_id == user_id)
    )
    text = repo.labeling_guide()
    with connection() as conn:
        row = conn.execute(statement).first()
        read_version = conn.execute(last_read).scalar()
    if row is None:
        return GuideOut(guide=text)
    return GuideOut(
        guide=text,
        version=row.version,
        updated_at=as_utc(row.created_at).isoformat(),
        updated_by=f"{row.first_name} {row.last_name}".strip() if row.first_name is not None else None,
        acknowledged=row.acked_at is not None,
        acknowledged_at=as_utc(row.acked_at).isoformat() if row.acked_at is not None else None,
        acknowledged_version=read_version,
    )


def write(repo: ProjectRepository, user_id: int, text: str) -> GuideOut:
    """Replace the guide. Its author has read it; everyone else is asked to again."""
    # The guide is the project's rulebook: the same permission as a class edit.
    authorise_project(repo.folder, user_id, write=True, action="admin")
    if text != repo.labeling_guide():
        version = repo.set_labeling_guide(text, user_id)
        if not current_actor().is_agent:
            _record(repo, user_id, version)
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
        _record(repo, user_id, current.version)
    return read(repo, user_id)


def _record(repo: ProjectRepository, user_id: int, version: int) -> None:
    row_id = (
        select(guide_version.c.id)
        .where(guide_version.c.project_id == repo.project_id, guide_version.c.version == version)
        .scalar_subquery()
    )
    try:
        with transaction() as conn:
            conn.execute(insert(guide_ack).values(guide_version_id=row_id, user_id=user_id))
    except IntegrityError:
        pass  # Acknowledged from another tab a moment ago.
