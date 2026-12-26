"""A full disk, wherever it is met: said as such, never as an unexpected error, and without a path."""

from __future__ import annotations

import errno
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path

import pytest
import sqlalchemy
from starlette.formparsers import MultiPartParser

from tests import incident_server
from tests.incident_server import api_of
from visiofirm.accounts.user import User, get_user_by_username
from visiofirm.agent.tools import calling
from visiofirm.agent.tools.base import ToolContext
from visiofirm.core.scratch import disk_is_full
from visiofirm.services import administration
from visiofirm.services.jobs import Job, JobHandle, JobState
from visiofirm.services.uploads import UploadArea

pytestmark = pytest.mark.slow
install = incident_server.install
PLACE = "/srv/visiofirm/secret-place"


def _no_space() -> None:
    raise OSError(errno.ENOSPC, "No space left on device", PLACE)


def _sqlite_is_full() -> None:
    """SQLite's own error, as SQLAlchemy passes it on."""
    engine = sqlalchemy.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.exec_driver_sql("CREATE TABLE kept (words TEXT)")
        connection.exec_driver_sql("PRAGMA max_page_count = 2")
        connection.exec_driver_sql("INSERT INTO kept VALUES (?)", ("x" * 100_000,))


def _postgresql_is_full() -> None:
    import psycopg.errors

    cause = psycopg.errors.DiskFull(f'could not extend file "{PLACE}": No space left on device')
    raise sqlalchemy.exc.OperationalError("INSERT", {}, cause) from cause


NEEDS_PSYCOPG = pytest.mark.skipif(find_spec("psycopg") is None, reason="needs the postgres extra")
FULL = pytest.mark.parametrize(
    "fails", [_no_space, _sqlite_is_full, pytest.param(_postgresql_is_full, marks=NEEDS_PSYCOPG)]
)


@FULL
def test_every_way_of_saying_it_is_known(fails: Callable[[], None]) -> None:
    with pytest.raises((OSError, sqlalchemy.exc.DBAPIError)) as met:
        fails()
    assert disk_is_full(met.value)


def test_other_errors_are_not_taken_for_it() -> None:
    with pytest.raises(sqlite3.OperationalError) as met:
        sqlite3.connect(":memory:").execute("SELECT * FROM nowhere")
    assert not disk_is_full(met.value)
    assert not disk_is_full(sqlite3.ProgrammingError("the module's own has no code"))
    assert not disk_is_full(OSError(errno.EACCES, "Permission denied"))


@FULL
def test_a_request_is_answered_507(install, monkeypatch, fails: Callable[[], None]) -> None:
    monkeypatch.setattr(administration, "live", lambda *_args, **_more: fails())
    answer = api_of(install).get("/admin/live")
    said = answer.json()
    assert answer.status_code == 507 and said["error"] == "insufficient_storage", answer.text
    assert "disk" in said["detail"] and said["incident"]
    assert PLACE not in answer.text and "INSERT" not in answer.text


def test_an_upload_cannot_start(install, monkeypatch) -> None:
    monkeypatch.setattr(UploadArea, "create", lambda _user: _no_space())
    answer = api_of(install).post("/uploads")
    assert answer.status_code == 507 and PLACE not in answer.text, answer.text


def test_the_form_itself_finds_no_room(install, monkeypatch) -> None:
    """Large files of a form wait in a temporary file; that is before any route of ours."""

    async def parse(_parser: MultiPartParser) -> None:
        _no_space()

    api = api_of(install)
    upload = api.post("/uploads").json()["upload_id"]
    monkeypatch.setattr(MultiPartParser, "parse", parse)
    answer = api.post(f"/uploads/{upload}/batch", files=[("files", ("a.png", b"x", "image/png"))])
    assert answer.status_code == 507, answer.text


def test_a_batch_leaves_no_half_file(install, monkeypatch) -> None:
    api = api_of(install)
    upload = api.post("/uploads").json()["upload_id"]
    opened = Path.open

    def refuse(self: Path, mode: str = "r", *args: object, **more: object) -> object:
        if self.name == "late.png" and "w" in mode:
            opened(self, mode, *args, **more).close()  # type: ignore[call-overload]
            _no_space()
        return opened(self, mode, *args, **more)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", refuse)
    answer = api.post(f"/uploads/{upload}/batch", files=[("files", ("late.png", b"x", "image/png"))])
    assert answer.status_code == 507, answer.text
    assert api.get(f"/uploads/{upload}").json()["files"] == {}


@FULL
def test_a_job_says_it(fails: Callable[[], None]) -> None:
    from visiofirm.services.job_running import execute

    job = Job(id="full-disk", kind="export", key="full-disk")

    def work(_handle: JobHandle) -> None:
        fails()

    execute(job, work, JobHandle(job))
    assert job.state is JobState.FAILED and job.error_code == "insufficient_storage"
    assert job.detail and "disk" in job.detail and PLACE not in job.detail


@FULL
def test_a_tool_says_it(install, monkeypatch, fails: Callable[[], None]) -> None:
    user = get_user_by_username("triager")
    assert user is not None
    context = ToolContext(user=User.of(user))
    broken = replace(calling.find("list_projects", context), handler=lambda _ctx, _args: fails())
    monkeypatch.setattr(calling, "find", lambda _name, _ctx: broken)
    result = calling.call(context, "list_projects", {})
    assert result.is_error and "disk" in result.text and PLACE not in result.text
