"""What a project says of itself: its name and description, how annotations look, and its labelling guide."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, insert, select, update

from visiofirm.db.engine import connection, transaction
from visiofirm.db.records import ProjectInfo
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import (
    _now,
    guide_ack,
    guide_version,
    image,
    membership,
    platform_setting,
    project,
    project_class,
    users,
    video,
)
from visiofirm.errors import AlreadyStored, Conflict, NotFound


@dataclass(frozen=True, slots=True)
class GuideReading:
    """The newest version of a guide, and what one person has read of it."""

    version: int
    updated_at: datetime
    updated_by: str | None
    acked_at: datetime | None
    last_read: int | None  # the newest version they acknowledged


class ProjectDetails:
    """One project's own row, and the versions of its guide."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope
        self._row = project.c.id == scope.project_id

    def info(self) -> ProjectInfo:
        with connection() as conn:
            return self._scope.read_info(conn)

    def is_archived(self) -> bool:
        """NotFound when it was deleted."""
        with connection() as conn:
            found = conn.execute(select(project.c.archived_at).where(self._row)).first()
        if found is None:
            raise NotFound("Project not found", project=self._scope.root.name)
        return found[0] is not None

    def archive(self) -> None:
        """An archived one keeps its date."""
        with self._scope.changing() as conn:
            active = project.c.archived_at.is_(None)
            conn.execute(update(project).where(self._row, active).values(archived_at=_now()))

    def update(self, *, name: str | None = None, description: str | None = None) -> None:
        """The display name and description; ``None`` leaves one as it is. The folder never changes."""
        given = {"name": name, "description": description}
        values = {key: value for key, value in given.items() if value is not None}
        if values:
            with transaction() as conn:
                conn.execute(update(project).where(self._row).values(**values))

    def a_file(self) -> str | None:
        """Where one of its pictures or videos is kept; ``None`` when it has none."""
        with connection() as conn:
            for table in (image, video):
                mine = select(table.c.path).where(table.c.project_id == self._scope.project_id)
                if path := conn.execute(mine.limit(1)).scalar_one_or_none():
                    return str(path)
        return None

    def set_style(self, style: Mapping[str, object]) -> None:
        """Replace how annotations are drawn, for all of them and class by class."""
        with transaction() as conn:
            conn.execute(update(project).where(self._row).values(annotation_style=json.dumps(style)))

    def carry_class_styles(self, moves: Mapping[str, str | None]) -> None:
        """After a class got another name, or ``None`` when it went: its layout goes with it.

        A layout is kept by the class's name alone: it stays while another task has a class of that name.
        """
        style = self.info().annotation_style
        classes = style.get("classes") if style else None
        if not style or not isinstance(classes, dict):
            return
        named = project_class.c.name.in_(list(moves))
        with connection() as conn:
            kept = conn.execute(
                select(project_class.c.name).where(
                    project_class.c.project_id == self._scope.project_id, named
                )
            )
            in_use = set(kept.scalars())
        for old, new in moves.items():
            entry = classes.get(old) if old in in_use else classes.pop(old, None)
            if new is not None and entry is not None:
                classes.setdefault(new, entry)
        self.set_style(style)

    def guide(self) -> str:
        """The labelling guide; empty without one."""
        with connection() as conn:
            text = conn.execute(select(project.c.labeling_guide).where(self._row)).scalar_one_or_none()
        return text or ""

    def set_guide(self, text: str, user_id: int | None) -> int:
        """Replace the guide, as a new version; returns its number."""
        newest = select(func.coalesce(func.max(guide_version.c.version), 0)).where(
            guide_version.c.project_id == self._scope.project_id
        )
        try:
            with transaction() as conn:
                version = int(conn.execute(newest).scalar_one()) + 1
                conn.execute(
                    insert(guide_version).values(
                        project_id=self._scope.project_id, version=version, body=text, created_by=user_id
                    )
                )
                conn.execute(update(project).where(self._row).values(labeling_guide=text))
        except AlreadyStored:
            raise Conflict(
                "Someone else just changed the guide; reload it", project=self._scope.root.name
            ) from None
        return version

    def guide_reading(self, user_id: int) -> GuideReading | None:
        """Who wrote the guide's newest version when, and what this person read; ``None`` before the first."""
        mine = guide_version.c.project_id == self._scope.project_id
        by_them = (guide_ack.c.guide_version_id == guide_version.c.id) & (guide_ack.c.user_id == user_id)
        newest = (
            select(
                guide_version.c.version,
                guide_version.c.created_at,
                users.c.first_name,
                users.c.last_name,
                guide_ack.c.acked_at,
            )
            .outerjoin(users, users.c.id == guide_version.c.created_by)
            .outerjoin(guide_ack, by_them)
            .where(mine)
            .order_by(guide_version.c.version.desc())
            .limit(1)
        )
        last_read = (
            select(func.max(guide_version.c.version))
            .join(guide_ack, guide_ack.c.guide_version_id == guide_version.c.id)
            .where(mine, guide_ack.c.user_id == user_id)
        )
        with connection() as conn:
            row = conn.execute(newest).first()
            read = conn.execute(last_read).scalar()
        if row is None:
            return None
        return GuideReading(
            version=row.version,
            updated_at=row.created_at,
            updated_by=f"{row.first_name} {row.last_name}".strip() if row.first_name is not None else None,
            acked_at=row.acked_at,
            last_read=read,
        )

    def acknowledge_guide(self, user_id: int, version: int) -> None:
        """This person has read a version, which can be said twice."""
        row_id = (
            select(guide_version.c.id)
            .where(guide_version.c.project_id == self._scope.project_id, guide_version.c.version == version)
            .scalar_subquery()
        )
        try:
            with transaction() as conn:
                conn.execute(insert(guide_ack).values(guide_version_id=row_id, user_id=user_id))
        except AlreadyStored:
            pass  # from another tab a moment ago


def id_of(folder: str) -> int | None:
    with connection() as conn:
        return conn.execute(select(project.c.id).where(project.c.folder == folder)).scalar_one_or_none()


def folder_of(project_id: int) -> str | None:
    with connection() as conn:
        return conn.execute(select(project.c.folder).where(project.c.id == project_id)).scalar_one_or_none()


def organisation_of(project_id: int) -> int | None:
    with connection() as conn:
        return conn.execute(select(project.c.org_id).where(project.c.id == project_id)).scalar_one_or_none()


def folder_marked(mark: str, *, made_by: int, org_id: int) -> str | None:
    """The first project with a setting of this name that a member made in a workspace, unless it is archived."""
    with connection() as conn:
        return conn.execute(
            select(project.c.folder)
            .join(membership, membership.c.org_id == project.c.org_id)
            .join(platform_setting, platform_setting.c.scope_id == project.c.id)
            .where(
                platform_setting.c.scope == "project",
                platform_setting.c.key == mark,
                membership.c.user_id == made_by,
                project.c.created_by == made_by,
                project.c.org_id == org_id,
                project.c.archived_at.is_(None),
            )
            .order_by(project.c.id)
            .limit(1)
        ).scalar_one_or_none()
