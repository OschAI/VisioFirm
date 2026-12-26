"""Files the SDK reads and writes, both clients: off the event loop, and nothing half-made left behind."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import httpx
import pytest
from test_sdk_transport import ZIP, ZIP_END


def test_async_file_work_stays_off_the_event_loop(tmp_path, monkeypatch):
    """Reading uploads, hashing, and writing a download all happen on other threads."""
    from visiofirm import AsyncClient
    from visiofirm.sdk import AsyncProject, _shared

    monkeypatch.setattr(_shared, "UPLOAD_CHUNK_BYTES", 4096)
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "small.bin").write_bytes(b"s" * 1000)
    (tmp_path / "in" / "large.bin").write_bytes(b"l" * 10_000)
    on_loop: list[str] = []
    received: dict[str, int] = {}

    class Watched(io.FileIO):
        def _seen(self, what: str) -> None:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            on_loop.append(f"{what} {self.name}")

        def read(self, size: int = -1) -> bytes:
            self._seen("read")
            return super().read(size)

        def write(self, data: bytes) -> int:
            self._seen("write")
            return super().write(data)

    def watched_open(path: Path, mode: str = "r", *args: object, **kwargs: object) -> io.FileIO:
        found = Watched(str(path), mode)
        found._seen("open")
        return found

    monkeypatch.setattr(Path, "open", watched_open)

    async def handler(request: httpx.Request) -> httpx.Response:
        received[request.url.path] = received.get(request.url.path, 0) + len(await request.aread())
        if request.url.path.endswith("/batch"):
            return httpx.Response(
                200, json={"stored": [{"filename": "small.bin", "size": 1000}], "rejected": []}
            )
        if request.url.path.endswith("/uploads"):
            return httpx.Response(201, json={"upload_id": "u1"})
        if request.url.path.endswith("/exports"):
            return httpx.Response(200, headers=ZIP, content=b"z" * 3_000_000 + ZIP_END)
        return httpx.Response(204)

    async def run() -> tuple[int, Path]:
        vf = AsyncClient("http://vf.test")
        await vf.aclose()
        vf._http = httpx.AsyncClient(base_url="http://vf.test", transport=httpx.MockTransport(handler))
        steps: list[int] = []

        def progress(done: int, total: int) -> None:
            asyncio.get_running_loop()  # a caller's callback still runs on its own loop
            steps.append(done)

        async with vf:
            staged = await vf.upload([tmp_path / "in"], progress=progress)
            assert steps[-1] == 11_000
            archive = await AsyncProject(vf, "Cars").export("coco", to=tmp_path / "a.zip", progress=progress)
            return staged.stored, archive

    stored, archive = asyncio.run(run())
    assert stored == 2 and on_loop == []
    assert received["/api/v1/uploads/u1/batch"] > 1000 and received["/api/v1/uploads/u1/chunks"] > 10_000
    assert archive.stat().st_size == 3_000_000 + len(ZIP_END)


class _Cut(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A download that goes on until the connection drops, or whoever reads it stops."""

    def __init__(self, blocks: int) -> None:
        self.blocks = blocks

    def __iter__(self):
        for _ in range(self.blocks):
            yield b"x" * 1024 * 1024
        raise httpx.ReadError("connection reset")

    async def __aiter__(self):
        for block in self:
            yield block
            await asyncio.sleep(0.01)


class _Stopped(BaseException):
    """What a progress callback may raise to give up, as Ctrl-C does."""


def _stop_at_once(*_: object) -> None:
    raise _Stopped


@pytest.mark.parametrize("ending", ["dropped", "callback", "unwritable"])
def test_a_download_that_fails_leaves_nothing_behind(tmp_path, ending):
    """The half-written ``<name>.part`` stayed for every end but a dropped connection."""
    from visiofirm import AsyncClient, Client
    from visiofirm.errors import VisioFirmError
    from visiofirm.sdk import AsyncProject, Project

    target = tmp_path / "a.zip"
    if ending == "unwritable":
        target.mkdir()  # the finished file cannot take its place
    progress = _stop_at_once if ending == "callback" else False
    expected = {"dropped": VisioFirmError, "callback": _Stopped, "unwritable": OSError}[ending]
    body = {"content": ZIP_END} if ending == "unwritable" else {"stream": _Cut(3)}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=ZIP, **body))

    vf = Client("http://vf.test")
    vf._http = httpx.Client(base_url="http://vf.test", transport=transport)
    with vf, pytest.raises(expected):
        Project(vf, "Cars").export("coco", to=target, progress=progress)

    async def run() -> None:
        other = AsyncClient("http://vf.test")
        other._http = httpx.AsyncClient(base_url="http://vf.test", transport=transport)
        async with other:
            with pytest.raises(expected):
                await AsyncProject(other, "Cars").export("coco", to=target, progress=progress)

    asyncio.run(run())
    assert [p.name for p in tmp_path.iterdir()] == (["a.zip"] if ending == "unwritable" else [])


def test_a_download_cancelled_at_any_moment_leaves_nothing_behind(tmp_path):
    from visiofirm import AsyncClient
    from visiofirm.sdk import AsyncProject

    async def run() -> None:
        vf = AsyncClient("http://vf.test")
        transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=ZIP, stream=_Cut(10_000)))
        vf._http = httpx.AsyncClient(base_url="http://vf.test", transport=transport)
        async with vf:
            for moment in range(25):
                task = asyncio.create_task(AsyncProject(vf, "Cars").export("coco", to=tmp_path / "a.zip"))
                await asyncio.sleep(moment * 0.002)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert list(tmp_path.iterdir()) == []

    asyncio.run(run())


def test_a_cancelled_download_is_closed_and_raises_the_cancellation(tmp_path):
    from visiofirm import AsyncClient
    from visiofirm.sdk import AsyncProject

    closed: list[bool] = []

    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield b"x" * 1024 * 1024
                await asyncio.sleep(0.01)

        async def aclose(self) -> None:
            closed.append(True)

    async def run() -> None:
        vf = AsyncClient("http://vf.test")
        await vf.aclose()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, headers=ZIP, stream=Endless()))
        vf._http = httpx.AsyncClient(base_url="http://vf.test", transport=transport)
        async with vf:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(AsyncProject(vf, "Cars").export("coco", to=tmp_path / "a.zip"), 0.2)

    asyncio.run(run())
    assert closed and list(tmp_path.iterdir()) == []
