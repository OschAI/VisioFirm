"""Set up the installs that an older version left, 1.6.1's and the beta's, as they were or on PostgreSQL."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlalchemy as sa
from alembic import command

from visiofirm.db.engine import create, get_engine
from visiofirm.db.schema import _config

HERE = Path(__file__).resolve().parent
HEAD_OF_1_6_1 = "0009_semantic_masks"
HEAD_OF_THE_BETA = "0022_keyboard"


def unpack(name: str | Path, root: Path) -> Path:
    """The install's cache folder: projects' files, and the SQLite database it left."""
    root = root.resolve()
    with zipfile.ZipFile(HERE / name) as archive:
        archive.extractall(root)
    script = root / "database.sql"
    with sqlite3.connect(root / "visiofirm.db") as database:
        rows = script.read_text(encoding="utf-8")
        # Paths as this system writes them: stored are the ones of the machine it ran on.
        database.executescript(re.sub(r"@CACHE@([^']*)", lambda m: str(root / m[1].lstrip("/")), rows))
    database.close()
    script.unlink()
    return root


@contextmanager
def database_of(cache: Path, head: str = HEAD_OF_1_6_1) -> Iterator[str]:
    """That database, or on PostgreSQL the same rows in one the migrations up to ``head`` made."""
    main = get_engine()
    old = create(f"sqlite:///{cache / 'visiofirm.db'}")
    if main.dialect.name != "postgresql":
        yield old.url.render_as_string()
        old.dispose()
        return
    name = f"vf_upgrade_{cache.name.lower()}_{os.getpid()}"
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    url = main.url.set(database=name).render_as_string(hide_password=False)
    new = create(url)
    _copy(old, new, head)
    old.dispose()
    new.dispose()
    yield url
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def _copy(old: sa.Engine, new: sa.Engine, head: str) -> None:
    config = _config()
    config.attributes["connection"] = new
    command.upgrade(config, head)  # these migrations make what that version's own did
    source, target = sa.MetaData(), sa.MetaData()
    source.reflect(old)
    target.reflect(new)
    with old.connect() as read, new.begin() as write:
        write.execute(sa.delete(target.tables["alembic_version"]))
        for table in target.sorted_tables:
            rows = [dict(row) for row in read.execute(sa.select(source.tables[table.name])).mappings()]
            if rows:
                write.execute(sa.insert(table), rows)
            if "id" in table.c and isinstance(table.c.id.type, sa.Integer):
                write.exec_driver_sql(
                    f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                    f"(SELECT coalesce(max(id), 0) + 1 FROM {table.name}), false)"
                )


def ask(script: str | Path, cache: Path, database_url: str, *arguments: str) -> object:
    """What a script, of this folder unless it has a path, prints as JSON, run with this version on that install."""
    environment = {
        **os.environ,
        "VISIOFIRM_CACHE_DIR": str(cache),
        "VISIOFIRM_DATABASE_URL": database_url,
        "PYTHONPATH": os.pathsep.join([str(HERE.parents[1]), str(HERE.parent), str(HERE)]),
    }
    ran = subprocess.run(
        [sys.executable, str(HERE / script), *arguments],
        env=environment,
        cwd=cache,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr[-4000:]
    return json.loads(ran.stdout)
