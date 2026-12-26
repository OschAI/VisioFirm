"""A server that is killed while it creates a project or adds files leaves no file without a record."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from numbered_clips import FRAMES

from visiofirm.db.engine import get_engine

SERVER = Path(__file__).with_name("killed_server.py")
KILLED = signal.SIGTERM if sys.platform == "win32" else -signal.SIGKILL
PICTURES = ["n0.png", "n1.png", "n2.png", "n3.png"]


@contextmanager
def _database(cache: Path) -> Iterator[str]:
    """A database of the installation's own."""
    main = get_engine()
    if main.dialect.name != "postgresql":
        yield f"sqlite:///{cache / 'visiofirm.db'}"
        return
    name = f"vf_stopped_{os.getpid()}"
    with main.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
        yield main.url.set(database=name).render_as_string(hide_password=False)
        conn.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")


def _run(cache: Path, url: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    paths = os.pathsep.join([str(SERVER.parents[1]), str(SERVER.parent), os.environ.get("PYTHONPATH", "")])
    environment = {
        **os.environ,
        "VISIOFIRM_CACHE_DIR": str(cache),
        "VISIOFIRM_DATABASE_URL": url,
        "PYTHONPATH": paths,
    }
    return subprocess.run(
        [sys.executable, str(SERVER), *arguments],
        env=environment, cwd=cache, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def _left_by(cache: Path, how: str, step: str) -> dict:
    """What the next server finds after one was killed at this step."""
    with _database(cache) as url:
        killed = _run(cache, url, "stop", how, step)
        assert killed.returncode == KILLED, killed.stderr[-3000:]
        next_one = _run(cache, url, "start")
    assert next_one.returncode == 0, next_one.stderr[-3000:]
    found = json.loads(next_one.stdout.splitlines()[-1])
    assert found["files"] == found["records"], "a file without a record, or a record without its file"
    assert set(found["folders"]) <= set(found["projects"]), (
        "a folder that no project is in keeps its name taken"
    )
    assert found["journals"] == 0
    return found


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    return tmp_path.resolve()


@pytest.mark.parametrize(
    "step",
    [
        "the row is made",
        "the folder is made",
        "a file is linked",
        "a file is half copied",
        "a file is in place",
        "the pictures have records",
        "the labels are next",
        "a file goes back",
        "the folder goes",
        "the project is not deleted yet",
        "the project is deleted",
    ],
)
def test_a_creation_that_is_killed(cache: Path, step: str) -> None:
    """Each picture is in the project or in its upload, from where it can be imported again."""
    found = _left_by(cache, "pictures", step)
    assert sorted([*(Path(path).name for path in found["records"]), *found["uploaded"]]) == PICTURES
    if step in (
        "a file goes back",
        "the folder goes",
        "the project is not deleted yet",
        "the project is deleted",
    ):
        assert found["projects"] == [], "its creation had failed"
    else:
        assert found["again"] == PICTURES


@pytest.mark.parametrize("step", ["the video has a record", "the video has frames", "the labels are next"])
def test_a_creation_with_a_video_that_is_killed(cache: Path, step: str) -> None:
    found = _left_by(cache, "video", step)
    assert [Path(path).name for path in found["records"]] == ["clip.mp4"]
    assert found["frames"] == [FRAMES], "a video without frames shows nothing"


@pytest.mark.parametrize(
    ("how", "step"),
    [
        ("direct", "a file is half sent"),
        ("direct", "the pictures have records"),
        ("scripted", "a file is copied"),
        ("scripted", "the pictures have records"),
    ],
)
def test_files_added_by_a_process_that_is_killed(cache: Path, how: str, step: str) -> None:
    found = _left_by(cache, how, step)
    assert found["projects"] == ["Stopped"]
    assert len(found["records"]) == (4 if step == "the pictures have records" else 0)


@pytest.mark.parametrize("step", ["the sample is half drawn", "the sample is not committed"])
def test_a_sample_project_that_is_killed(cache: Path, step: str) -> None:
    """It is made in one transaction, so it is gone whole, with its folder."""
    assert _left_by(cache, "sample", step)["projects"] == []
