"""Servers that start at the same moment on an install to upgrade, again and again; print how each start ended.

``argv[1]`` rounds of three, each on a copy of the database as it was; with ``argv[2]``, on an empty one.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy.engine import make_url

from visiofirm.db.engine import dispose
from visiofirm.db.schema import current_revision, head_revision, migrate

SERVERS = 3


def _start(moment: float) -> int:
    """The process of a server that starts then; it ends with 0 once its database is up to date."""
    child = os.fork()
    if child:
        return child
    try:
        time.sleep(max(0.0, moment - time.time()))
        migrate()
        os._exit(0)
    except BaseException as error:
        print(repr(error)[:500], file=sys.stderr, flush=True)
    os._exit(1)


def main() -> None:
    # Both have to be given: this deletes the database, which must never be the one of the person who runs it.
    folder, url = Path(os.environ["VISIOFIRM_CACHE_DIR"]), make_url(os.environ["VISIOFIRM_DATABASE_URL"])
    path = Path(url.database or "")
    assert path.parent == folder
    before = path.with_suffix(".before")
    shutil.copy(path, before)
    ends = Counter[str]()
    for _ in range(int(sys.argv[1])):
        dispose()
        for left in path.parent.glob(path.name + "*"):
            left.unlink()
        if len(sys.argv) < 3:
            shutil.copy(before, path)
        moment = time.time() + 0.1
        for child in [_start(moment) for _ in range(SERVERS)]:
            code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            ends["started" if code == 0 else "failed"] += 1
        assert current_revision() == head_revision()
    print(json.dumps(ends))


if __name__ == "__main__":
    main()
