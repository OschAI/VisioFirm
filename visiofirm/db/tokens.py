"""What a project's deletion changes in access tokens; :mod:`visiofirm.accounts.tokens` does the rest."""

from __future__ import annotations

import json

from sqlalchemy import Connection, select, update

from visiofirm.db.engine import lock_rows
from visiofirm.db.tables import access_token


def forget_project(conn: Connection, folder: str) -> None:
    """Take a deleted project out of the tokens limited to it, so that none opens a later one of its name.

    A token limited to that project alone keeps an empty limit, which opens nothing.
    """
    naming = [token_id for token_id, folders in _limits(conn) if folder in folders]
    if not naming:
        return
    # Locked, then read again: another of its projects may be deleted at the same moment.
    lock_rows(conn, access_token.c.id, naming)
    for token_id, folders in _limits(conn):
        if folder in folders:
            left = json.dumps([name for name in folders if name != folder])
            conn.execute(update(access_token).where(access_token.c.id == token_id).values(projects=left))


def _limits(conn: Connection) -> list[tuple[int, list[str]]]:
    limited = select(access_token.c.id, access_token.c.projects).where(access_token.c.projects.is_not(None))
    return [(token_id, json.loads(projects)) for token_id, projects in conn.execute(limited)]
