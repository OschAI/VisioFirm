"""Upgrade an install one revision at a time, each broken off again and again before it may end; print what was lost.

The process dies as in a power cut, after the first, second, fourth, eighth ... statement of a revision, or after
every ``argv[1]``-th one; with ``whole``, of the upgrade with all revisions in it, as a server runs it. What is left
has to be what was there before, until all of it is stored.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import event
from sqlalchemy.engine import make_url

from visiofirm.config import get_settings
from visiofirm.db.engine import dispose, get_engine
from visiofirm.db.schema import _config, current_revision

KILLED = 9


def _stored() -> list[str]:
    path = make_url(get_settings().database_url).database
    assert path is not None
    database = sqlite3.connect(path)
    try:
        return list(database.iterdump())
    finally:
        database.close()


def _dies(revision: str, after: int) -> bool:
    """Whether an upgrade to ``revision`` in a process of its own was killed after that many statements."""
    dispose()
    child = os.fork()
    if child:
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        if code not in (0, KILLED):
            raise RuntimeError(f"The upgrade to {revision} failed after it was broken off (above)")
        return code == KILLED
    left = after

    def count(*_: object) -> None:
        nonlocal left
        left -= 1
        if left == 0:
            os._exit(KILLED)

    try:
        event.listen(get_engine(), "after_cursor_execute", count)
        command.upgrade(_config(), revision)
        os._exit(0)
    except BaseException as error:
        print(revision, after, repr(error)[:500], file=sys.stderr, flush=True)
    os._exit(1)


def main() -> None:
    assert os.environ["VISIOFIRM_CACHE_DIR"] and os.environ["VISIOFIRM_DATABASE_URL"]  # never a person's own
    whole = sys.argv[1:] == ["whole"]
    step = int(sys.argv[1]) if sys.argv[1:] and not whole else 0
    begun = current_revision()
    later = [r.revision for r in ScriptDirectory.from_config(_config()).iterate_revisions("head", begun)]
    changed, broken_off = [], {}
    for revision in later[:1] if whole else reversed(later):
        before, after = _stored(), 1
        broken_off[revision] = 0
        while _dies(revision, after):
            if current_revision() == revision:
                break  # it died after all of it was stored
            broken_off[revision] += 1
            if _stored() != before:
                changed.append(f"{revision} after {after} statements")
                before = _stored()
            after = after + step if step else after * 2
    print(json.dumps({"changed": changed, "broken_off": broken_off, "revision": current_revision()}))


if __name__ == "__main__":
    main()
