"""Clear what deleted projects left behind, before a new project inherits it.

Revision ID: 0024_deleted_projects
Revises: 0023_run_predictions

Project settings, people's views of a project's images and the projects a token
is limited to name a project without a foreign key, so they outlived it; SQLite
could then give its id to a new project, and anyone its name. This deletes those
of projects that are gone, and those older than the project they now point at,
which a new project inherited.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0024_deleted_projects"
down_revision = "0023_run_predictions"
branch_labels = None
depends_on = None

_GRID = "grid:"

_project = sa.table(
    "project",
    sa.column("id", sa.Integer),
    sa.column("folder", sa.String),
    sa.column("created_at", sa.DateTime(timezone=True)),
)
_setting = sa.table(
    "platform_setting",
    sa.column("scope", sa.String),
    sa.column("scope_id", sa.Integer),
    sa.column("key", sa.String),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_token = sa.table(
    "access_token",
    sa.column("id", sa.Integer),
    sa.column("projects", sa.Text),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def upgrade() -> None:
    conn = op.get_bind()
    by_id: dict[int, datetime] = {}
    by_folder: dict[str, datetime] = {}
    for project_id, folder, created_at in conn.execute(sa.select(_project)):
        by_id[project_id] = by_folder[folder] = _utc(created_at)

    rows = conn.execute(
        sa.select(_setting).where(
            sa.or_(
                _setting.c.scope == "project",
                sa.and_(_setting.c.scope == "user", _setting.c.key.startswith(_GRID)),
            )
        )
    ).all()
    for scope, scope_id, key, updated_at in rows:
        created = by_id.get(scope_id if scope == "project" else int(key.removeprefix(_GRID)))
        if created is None or _utc(updated_at) < created:
            conn.execute(
                sa.delete(_setting).where(
                    _setting.c.scope == scope, _setting.c.scope_id == scope_id, _setting.c.key == key
                )
            )

    limited = conn.execute(sa.select(_token).where(_token.c.projects.is_not(None))).all()
    for token_id, projects, created_at in limited:
        folders = json.loads(projects)
        left = [name for name in folders if name in by_folder and by_folder[name] <= _utc(created_at)]
        if left != folders:
            conn.execute(sa.update(_token).where(_token.c.id == token_id).values(projects=json.dumps(left)))


def downgrade() -> None:
    """Nothing to put back: the rows belonged to projects that no longer exist."""
