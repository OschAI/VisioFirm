"""What VisioFirm asks its database, step by step, for a fixed walk through the product.

``python -m tools.statements`` rewrites the golden files of ``tests/test_statements.py``:
SQLite's, and PostgreSQL's when ``VISIOFIRM_DATABASE_URL`` names a server where the role may
create databases. The walk runs in a process of its own, on a cache folder and a database that
are new each time, so nothing of this machine's reaches the record.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlalchemy as sa

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden"
COMMAND = "python -m tools.statements"


def golden_file(backend: str) -> Path:
    return GOLDEN / f"statements_{backend}.txt"


def record(server: str = "") -> str:
    """Take the walk on SQLite, or in a database of its own on the PostgreSQL ``server``."""
    with (
        tempfile.TemporaryDirectory(prefix="visiofirm-statements-", ignore_cleanup_errors=True) as folder,
        _database(server) as url,
    ):
        kept = {name: value for name, value in os.environ.items() if not name.startswith("VISIOFIRM_")}
        env = {**kept, "VISIOFIRM_CACHE_DIR": str(Path(folder) / "cache"), "PYTHONPATH": str(ROOT)}
        if url:
            env["VISIOFIRM_DATABASE_URL"] = url
        out = Path(folder) / "statements.txt"
        ran = subprocess.run(
            [sys.executable, "-m", "tools.statements.walk", str(out)],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if ran.returncode:
            raise RuntimeError(f"The walk failed:\n{ran.stdout[-2000:]}\n{ran.stderr[-6000:]}")
        return out.read_text(encoding="utf-8")


@contextmanager
def _database(server: str) -> Iterator[str]:
    if not server:
        yield ""
        return
    name = f"visiofirm_statements_{os.getpid()}"
    drop = f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"
    engine = sa.create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql(drop)
            conn.exec_driver_sql(f"CREATE DATABASE {name}")
            # Thrown away in a moment: nothing in it is worth waiting for the disk.
            conn.exec_driver_sql(f"ALTER DATABASE {name} SET synchronous_commit TO off")
        yield sa.make_url(server).set(database=name).render_as_string(hide_password=False)
    finally:
        with engine.connect() as conn:
            conn.exec_driver_sql(drop)
        engine.dispose()
