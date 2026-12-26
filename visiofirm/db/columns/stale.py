"""Columns to work out again after a change of many items.

Working them out takes seconds where the change takes a moment, and holds the images it changes: it waits for
the commit. The change stores that they are left to do, and when somebody last set about it, so that a server
finds them if nobody got to them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, select, update

from visiofirm.db import settings
from visiofirm.db.columns.stored import refresh_all
from visiofirm.db.engine import after_commit, connection, transaction
from visiofirm.db.tables import _now, platform_setting, project

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope

# As many items are worked out in the transaction that changes them; more, after it.
MANY = 200
_LEFT = "columns_to_refresh"
# Whoever refreshes them says so as often as it stores some. After this long without a word another may
# try: that one has stopped, or failed.
PAUSE = timedelta(minutes=5)

Refresher = Callable[["ProjectScope"], object]


def refresh_left(scope: ProjectScope, progress: Callable[[int, int], None] | None = None) -> int:
    """Work out every column of the project, which settles what was left before it began; how many items."""
    left = token(scope)

    def under_way(done: int, total: int) -> None:
        _take(scope.project_id, timedelta(0))
        if progress is not None:
            progress(done, total)

    done = refresh_all(scope, progress=progress if left is None else under_way)
    if left is not None:
        settle(scope, left)
    return done


_refresher: Refresher = refresh_left  # here and now, unless a server has jobs for it


@contextmanager
def refreshed_by(refresher: Refresher) -> Iterator[None]:
    """Have ``refresher`` called after each such change, while the block lasts."""
    global _refresher
    before, _refresher = _refresher, refresher
    try:
        yield
    finally:
        _refresher = before


def leave(scope: ProjectScope) -> None:
    """In the transaction of a change: the columns are left for when it is stored."""
    settings.put("project", scope.project_id, _LEFT, uuid.uuid4().hex)
    after_commit(lambda: _refresh(scope))


def _refresh(scope: ProjectScope) -> None:
    _refresher(scope)


def token(scope: ProjectScope) -> str | None:
    """Which change left columns to refresh last; ``None`` once they are."""
    found = settings.get("project", scope.project_id, _LEFT)
    return found if isinstance(found, str) else None


def settle(scope: ProjectScope, done: str) -> None:
    """They are refreshed as of the change ``done``, unless another came after it."""
    settings.drop("project", scope.project_id, _LEFT, done)


def due() -> list[tuple[int, str]]:
    """The projects, by id and folder, with columns left that nobody is refreshing."""
    found = select(project.c.id, project.c.folder).join(
        platform_setting, platform_setting.c.scope_id == project.c.id
    )
    with connection() as conn:
        rows = conn.execute(found.where(*_unclaimed(PAUSE)).order_by(project.c.id))
        return [(row.id, row.folder) for row in rows]


def claim(project_id: int) -> bool:
    """Refresh a project's columns: others keep off for a while. False when another was first."""
    return _take(project_id, PAUSE)


def _take(project_id: int, pause: timedelta) -> bool:
    mine = update(platform_setting).where(platform_setting.c.scope_id == project_id, *_unclaimed(pause))
    with transaction() as conn:
        # One statement: of two servers the second finds the time moved on.
        return conn.execute(mine.values(updated_at=_now())).rowcount == 1


def _unclaimed(pause: timedelta) -> tuple[ColumnElement[bool], ...]:
    return (
        platform_setting.c.scope == "project",
        platform_setting.c.key == _LEFT,
        platform_setting.c.updated_at <= _now() - pause,
    )
