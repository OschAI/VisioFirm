"""An upload stopped by Ctrl-C or a cancelled task, both clients: removed, or its id is named."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

import httpx
import pytest
from test_sdk_transport import Server, ask, both, cars

from visiofirm.sdk import AsyncClient

STOPS = {"blocking": KeyboardInterrupt, "async": asyncio.CancelledError}


class Stopping:
    """A server at which the client is stopped while it sends ``at``; ``leaving`` answers the removal."""

    def __init__(self, kind: str, at: str, leaving: Callable[[], httpx.Response]) -> None:
        self.stop, self.at, self.leaving = STOPS[kind], at, leaving
        self.removed: list[str] = []
        self.timeouts: list[dict[str, float]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            self.removed.append(request.url.path)
            self.timeouts.append(request.extensions["timeout"])
            return self.leaving()
        if request.url.path.endswith(self.at):
            raise self.stop
        if request.url.path.endswith("/batch"):
            return httpx.Response(200, json={"stored": [], "rejected": []})
        return httpx.Response(200, json={"upload_id": "u1", "files": {}, "pending_chunks": {}})


def gone() -> httpx.Response:
    return httpx.Response(204)


def unanswered() -> httpx.Response:
    raise httpx.ReadTimeout("nothing came")


def stopped_again() -> httpx.Response:
    raise KeyboardInterrupt


USES = {
    "create_project": lambda client, files: client.create_project("Cars", files=files),
    "from_template": lambda client, files: client.create_project_from_template("t", "Cars", files=files),
    "import_files": lambda client, files: cars(client).import_files(files),
}
importing = pytest.mark.parametrize("use", USES)


@pytest.fixture
def files(tmp_path) -> list:
    (tmp_path / "a.png").write_bytes(b"x")
    return [tmp_path]


def stopped(kind: str, server: Stopping, use: Callable) -> str:
    """What the exception says beside its message."""
    with pytest.raises(server.stop) as told:
        ask(kind, Server(server), use)
    return " ".join(getattr(told.value, "__notes__", []))


@both
@importing
def test_an_upload_stopped_on_its_way_into_a_project_is_removed(kind, use, files):
    server = Stopping(kind, "/batch", gone)
    assert stopped(kind, server, lambda client: USES[use](client, files)) == ""
    assert server.removed == ["/api/v1/uploads/u1"]
    assert max(server.timeouts[0].values()) <= 5  # whoever stops it does not wait for a minute


@both
@importing
@pytest.mark.parametrize("leaving", [unanswered, stopped_again, lambda: httpx.Response(503)])
def test_a_stopped_upload_that_could_not_be_removed_is_named(kind, use, files, leaving):
    server = Stopping(kind, "/batch", leaving)
    assert "u1" in stopped(kind, server, lambda client: USES[use](client, files))
    assert len(server.removed) == 1


@both
@pytest.mark.parametrize(
    ("use", "at"),
    [*((use, "/projects") for use in USES if use != "import_files"), ("import_files", "/imports")],
)
def test_an_upload_the_server_may_be_importing_is_named_and_left(kind, use, at, files):
    server = Stopping(kind, at, gone)
    assert "u1" in stopped(kind, server, lambda client: USES[use](client, files))
    assert server.removed == []


@both
@pytest.mark.parametrize(
    "use",
    [
        lambda client, files: client.upload(files),
        lambda client, files: client.upload(files, upload_id="u1"),
        lambda client, files: cars(client).import_files(files, upload_id="u1"),
    ],
    ids=["upload", "resumed upload", "resumed import"],
)
def test_an_upload_that_can_be_gone_on_with_is_named_and_left(kind, use, files):
    server = Stopping(kind, "/batch", gone)
    assert "u1" in stopped(kind, server, lambda client: use(client, files))
    assert server.removed == []


def test_a_task_cancelled_twice_while_uploading_ends_at_once_and_names_the_upload(files):
    async def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE" or request.url.path.endswith("/batch"):
            await asyncio.sleep(60)
        return httpx.Response(200, json={"upload_id": "u1"})

    async def run() -> None:
        async with AsyncClient("http://vf.test") as client:
            client._http = httpx.AsyncClient(base_url="http://vf.test", transport=httpx.MockTransport(answer))
            task = asyncio.create_task(client.create_project("Cars", files=files))
            for _ in range(2):
                await asyncio.sleep(0.2)
                task.cancel()
            with pytest.raises(asyncio.CancelledError) as told:
                await task
            assert "u1" in told.value.__notes__[0]

    started = time.monotonic()
    asyncio.run(run())
    assert time.monotonic() - started < 5
