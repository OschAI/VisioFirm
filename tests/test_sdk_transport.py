"""The SDK on a bad day, both clients: servers that do not answer, requests that may or may not be sent
again, tasks that are cancelled, and files too large for memory."""

from __future__ import annotations

import asyncio
import inspect
import socket
import threading
import time
import tracemalloc
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from visiofirm.errors import NotFound, Unreachable
from visiofirm.sdk import AsyncClient, AsyncJob, AsyncProject, Client, Job, Project

both = pytest.mark.parametrize("kind", ["blocking", "async"])
MB = 1024 * 1024
ZIP = {"content-type": "application/zip"}
ZIP_END = b"PK\x05\x06" + bytes(18)  # all of an archive that holds nothing


class Server(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """Answers with ``answer``, having read the body a part at a time, as a socket would."""

    def __init__(self, answer: Callable[[httpx.Request], httpx.Response]) -> None:
        self.answer = answer
        self.bodies: list[int] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(sum(len(part) for part in request.stream))
        return self.answer(request)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(sum([len(part) async for part in request.stream]))
        return self.answer(request)


def ask(kind: str, server: Server, use: Callable, **options: object) -> object:
    """What ``use(client)`` gives, awaited where it has to be."""
    options = {"backoff": 0.0, **options}
    if kind == "blocking":
        client = Client("http://vf.test", **options)
        client._http = httpx.Client(base_url="http://vf.test", transport=server)
        with client:
            return use(client)

    async def run() -> object:
        awaited = AsyncClient("http://vf.test", **options)
        awaited._http = httpx.AsyncClient(base_url="http://vf.test", transport=server)
        async with awaited:
            found = use(awaited)
            return await found if inspect.isawaitable(found) else found

    return asyncio.run(run())


def cars(client: Client | AsyncClient) -> Project | AsyncProject:
    return (AsyncProject if isinstance(client, AsyncClient) else Project)(client, "Cars")


# ------------------------------------------------------------------ time limits
@pytest.fixture
def silent() -> Iterator[tuple[str, list[bytes]]]:
    """A server that takes requests and never answers, and what it was sent."""
    heard: list[bytes] = []
    with closing(socket.create_server(("127.0.0.1", 0))) as listening:

        def listen() -> None:
            open_ones = []
            while True:
                try:
                    connection, _ = listening.accept()
                except OSError:
                    break
                open_ones.append(connection)
                heard.append(connection.recv(65536))
            for connection in open_ones:
                connection.close()

        threading.Thread(target=listen, daemon=True).start()
        yield f"http://127.0.0.1:{listening.getsockname()[1]}", heard


@both
@pytest.mark.parametrize(("method", "sent"), [("GET", 2), ("POST", 1)])
def test_a_server_that_does_not_answer_is_given_up_on(silent, kind, method, sent):
    """In the time the client has for it; a read is asked again, a write may have been done."""
    url, heard = silent
    started = time.monotonic()

    async def awaited() -> None:
        async with AsyncClient(url, timeout=0.2, retries=1, backoff=0.0) as client:
            await client.request(method, "/projects")

    with pytest.raises(Unreachable) as gone:
        if kind == "async":
            asyncio.run(awaited())
        else:
            with Client(url, timeout=0.2, retries=1, backoff=0.0) as client:
                client.request(method, "/projects")
    assert gone.value.context["cause"].startswith("ReadTimeout")
    assert time.monotonic() - started < 5
    assert len(heard) == sent


@both
def test_waiting_for_a_scene_ends_when_its_time_is_over(kind):
    server = Server(lambda request: httpx.Response(200, json={"scene": "a.ply", "ready": False}))
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="a.ply"):
        ask(kind, server, lambda client: cars(client).scene("a.ply", timeout=0.2, poll=30))
    assert time.monotonic() - started < 5


@both
@pytest.mark.parametrize("follow", ["wait", "events"])
def test_waiting_for_a_job_ends_when_its_time_is_over(kind, follow):
    """It slept a whole ``poll`` more, however little time was left."""
    running = {"id": "j1", "kind": "t", "state": "running", "progress": 5}
    server = Server(lambda request: httpx.Response(200, json=running))

    async def followed(job: AsyncJob) -> None:
        async for _ in job.events(timeout=0.2, poll=30):
            pass

    def use(client: Client | AsyncClient) -> object:
        job = client.job("j1")
        if follow == "wait":
            return job.wait(timeout=0.2, poll=30)
        return list(job.events(timeout=0.2, poll=30)) if isinstance(job, Job) else followed(job)

    started = time.monotonic()
    with pytest.raises(TimeoutError, match="j1"):
        ask(kind, server, use)
    assert time.monotonic() - started < 5


# ---------------------------------------------------------------------- retries
LOST = [httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError]
NEVER_SENT = [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout]


@both
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("failure", [*LOST, *NEVER_SENT, 502, 503, 504])
def test_a_write_is_sent_again_only_when_it_was_never_sent(kind, method, failure):
    def answer(request: httpx.Request) -> httpx.Response:
        if isinstance(failure, int):
            return httpx.Response(failure)
        raise failure("lost", request=request)

    server = Server(answer)
    with pytest.raises(Unreachable):
        ask(kind, server, lambda client: client.request(method, "/projects"), retries=2)
    again = method == "GET" or failure in NEVER_SENT
    assert len(server.bodies) == (3 if again else 1)


@both
def test_an_upload_sent_again_is_sent_whole(kind, tmp_path):
    """A batch of files may be sent twice, and the second time starts at the beginning of each."""
    (tmp_path / "a.bin").write_bytes(b"a" * 3 * MB)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/uploads":
            return httpx.Response(201, json={"upload_id": "u1"})
        if len(server.bodies) == 2:
            raise httpx.ReadError("lost", request=request)
        return httpx.Response(200, json={"stored": [{"filename": "a.bin", "size": 3 * MB}], "rejected": []})

    server = Server(answer)
    assert ask(kind, server, lambda client: client.upload([tmp_path / "a.bin"])).stored == 1
    _, first, second = server.bodies
    assert first == second > 3 * MB


class _Dropped(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A body that never comes, of a connection that is closed."""

    def __init__(self) -> None:
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        raise httpx.ReadError("connection reset")

    async def __aiter__(self):
        raise httpx.ReadError("connection reset")
        yield b""

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        self.closed = True


@both
def test_a_refused_download_whose_reason_is_lost_is_an_error_of_ours(kind, tmp_path):
    """httpx's own ``ReadError`` came through, and the connection stayed open."""
    bodies: list[_Dropped] = []

    def answer(request: httpx.Request) -> httpx.Response:
        bodies.append(_Dropped())
        return httpx.Response(404, stream=bodies[-1])

    with pytest.raises(Unreachable):
        ask(kind, Server(answer), lambda client: cars(client).export("coco", to=tmp_path / "a.zip"))
    assert [body.closed for body in bodies] == [True] and list(tmp_path.iterdir()) == []


@both
def test_a_refusal_is_not_asked_again(kind):
    server = Server(lambda request: httpx.Response(404, json={"error": "not_found", "detail": "No"}))
    with pytest.raises(NotFound):
        ask(kind, server, lambda client: client.request("GET", "/projects/x"))
    assert len(server.bodies) == 1


# ------------------------------------------------------------ cancelled requests
def test_a_cancelled_request_is_not_sent_again():
    sent: list[str] = []

    async def never(request: httpx.Request) -> httpx.Response:
        sent.append(request.method)
        await asyncio.sleep(60)
        raise AssertionError

    async def run() -> None:
        async with AsyncClient("http://vf.test") as client:
            client._http = httpx.AsyncClient(base_url="http://vf.test", transport=httpx.MockTransport(never))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(client.projects(), 0.05)
            await asyncio.sleep(0.05)

    asyncio.run(run())
    assert sent == ["GET"]


@pytest.fixture
def opening() -> threading.Event:
    """Set once a file begins to be opened."""
    return threading.Event()


@pytest.fixture
def slow_disk(monkeypatch, opening) -> list[object]:
    """Every file opened, each after a while."""
    opened: list[object] = []
    really = Path.open

    def slowly(path: Path, *args: object, **options: object) -> object:
        opening.set()
        time.sleep(0.2)
        opened.append(really(path, *args, **options))
        return opened[-1]

    monkeypatch.setattr(Path, "open", slowly)
    return opened


@pytest.mark.parametrize("sender", ["batch", "chunks", "project"])
def test_files_being_opened_when_a_task_is_cancelled_are_closed(
    tmp_path, monkeypatch, slow_disk, opening, sender
):
    """They were opened to the end on their thread, and nobody closed them."""
    from visiofirm.sdk import _shared

    if sender == "chunks":
        monkeypatch.setattr(_shared, "UPLOAD_CHUNK_BYTES", 10)
    (tmp_path / "a.png").write_bytes(b"x" * 100)
    server = Server(lambda request: httpx.Response(201, json={"upload_id": "u1"}))
    # write_bytes opens it too
    slow_disk.clear()
    opening.clear()

    async def use(client: AsyncClient) -> None:
        sending = cars(client).upload(tmp_path) if sender == "project" else client.upload([tmp_path])
        task = asyncio.ensure_future(sending)
        assert await asyncio.to_thread(opening.wait, 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    ask("async", server, use)
    assert len(slow_disk) == 1 and all(file.closed for file in slow_disk)


def test_a_task_cancelled_twice_leaves_no_part_of_a_file(tmp_path, slow_disk):
    """The second time ended the wait for the thread, which then made the file after the cleaning up."""
    server = Server(lambda request: httpx.Response(200, headers=ZIP, content=ZIP_END))

    async def use(client: AsyncClient) -> None:
        task = asyncio.create_task(cars(client).export("coco", to=tmp_path / "a.zip"))
        for _ in range(2):
            await asyncio.sleep(0.05)
            task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.3)

    ask("async", server, use)
    assert list(tmp_path.iterdir()) == [] and all(file.closed for file in slow_disk)


# ------------------------------------------------------------------ large files
def _peak(work: Callable[[], object]) -> int:
    """The most memory Python had at once while ``work`` was done."""
    tracemalloc.start()
    try:
        work()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.fixture
def large(tmp_path) -> Path:
    path = tmp_path / "in" / "large.png"
    path.parent.mkdir()
    with path.open("wb") as file:
        file.truncate(64 * MB)
    return path


@both
def test_a_large_image_is_sent_a_block_at_a_time(kind, large):
    server = Server(lambda request: httpx.Response(200, json={"added": 1, "received": 1, "rejected": []}))
    peak = _peak(lambda: ask(kind, server, lambda client: cars(client).upload(large)))
    assert server.bodies[0] > 64 * MB and peak < 16 * MB


@both
def test_a_large_upload_is_sent_a_chunk_at_a_time(kind, large):
    server = Server(lambda request: httpx.Response(201, json={"upload_id": "u1"}))
    peak = _peak(lambda: ask(kind, server, lambda client: client.upload([large])))
    assert sum(server.bodies) > 64 * MB and max(server.bodies) < 9 * MB and peak < 40 * MB


class _Large(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        for _ in range(64 * 16):
            yield bytes(MB // 16)
        yield ZIP_END

    async def __aiter__(self):
        for part in self:
            yield part


@both
def test_a_large_download_is_written_a_block_at_a_time(kind, tmp_path):
    server = Server(lambda request: httpx.Response(200, headers=ZIP, stream=_Large()))
    target = tmp_path / "a.zip"
    peak = _peak(lambda: ask(kind, server, lambda client: cars(client).export("coco", to=target)))
    assert target.stat().st_size == 64 * MB + len(ZIP_END) and peak < 16 * MB
