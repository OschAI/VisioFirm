"""An upgrade that is broken off, by a crash or a power cut, starts again where it was."""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from v161.unpacked import ask, unpack

from visiofirm.db.engine import create, get_engine
from visiofirm.db.schema import _config, head_revision

needs_fork = pytest.mark.skipif(not hasattr(os, "fork"), reason="the servers are forks of one process")


@needs_fork
@pytest.mark.parametrize("install", ["install.zip", "../beta/install.zip"])
def test_a_revision_that_is_broken_off_leaves_nothing_behind(install: str, tmp_path: Path) -> None:
    if get_engine().dialect.name == "postgresql":
        pytest.skip("PostgreSQL takes back a whole upgrade by itself")
    cache = unpack(install, tmp_path)
    ended = ask("broken_off.py", cache, f"sqlite:///{cache / 'visiofirm.db'}")
    assert isinstance(ended, dict)
    assert ended["changed"] == []
    assert ended["revision"] == head_revision()
    assert all(ended["broken_off"].values()), "a revision was never broken off"


@needs_fork
@pytest.mark.parametrize("install", ["install.zip", "../beta/install.zip"])
def test_an_upgrade_that_is_broken_off_leaves_nothing_behind(install: str, tmp_path: Path) -> None:
    if get_engine().dialect.name == "postgresql":
        pytest.skip("PostgreSQL takes back a whole upgrade by itself")
    cache = unpack(install, tmp_path)
    ended = ask("broken_off.py", cache, f"sqlite:///{cache / 'visiofirm.db'}", "whole")
    assert isinstance(ended, dict)
    assert ended["changed"] == []
    assert ended["revision"] == head_revision()
    assert ended["broken_off"][head_revision()] > 5


@needs_fork
@pytest.mark.parametrize("install", ["install.zip", "../beta/install.zip", None])
def test_servers_that_start_at_once_all_start(install: str | None, tmp_path: Path) -> None:
    """One upgrades, or makes the database, and the others wait for it."""
    if get_engine().dialect.name == "postgresql":
        pytest.skip("PostgreSQL has a lock for it, and no file to copy for each round")
    cache = unpack(install, tmp_path) if install else tmp_path.resolve()
    url = f"sqlite:///{cache / 'visiofirm.db'}"
    if install is None:
        (cache / "visiofirm.db").touch()
    ended = ask("start_together.py", cache, url, "10", *([] if install else ["empty"]))
    assert ended == {"started": 30}


def test_a_server_that_waits_for_anothers_upgrade_says_so(caplog: pytest.LogCaptureFixture) -> None:
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite waits by itself")
    caplog.set_level("INFO", logger="visiofirm")
    with ThreadPoolExecutor(1) as other, get_engine().connect() as upgrading:
        script = ScriptDirectory.from_config(_config())
        lock = re.search(r"UPGRADE_LOCK = ([\d_]+)", Path(script.env_py_location).read_text(encoding="utf-8"))
        assert lock is not None
        upgrading.exec_driver_sql(f"SELECT pg_advisory_xact_lock({int(lock[1])})")
        waiting = other.submit(command.upgrade, _config(), "head")
        until = time.monotonic() + 20
        while "Another server is upgrading the database" not in caplog.text:
            assert time.monotonic() < until and not waiting.done()
            time.sleep(0.05)
        upgrading.rollback()
        waiting.result(timeout=20)


def test_foreign_keys_hold_again_after_an_upgrade(tmp_path: Path) -> None:
    """They are off while tables are rebuilt; the connection goes back to the pool."""
    if get_engine().dialect.name == "postgresql":
        pytest.skip("PostgreSQL never has them off")
    own = create(f"sqlite:///{tmp_path / 'new.db'}")
    config = _config()
    config.attributes["connection"] = own
    command.upgrade(config, "head")
    with own.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    own.dispose()
