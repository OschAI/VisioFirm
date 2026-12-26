"""What is written to the storage and to the disk, and what is taken away again, when several do it at once."""

from __future__ import annotations

import asyncio
import io
import os
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from media_site import Bucket, Site, four_pictures, media_site
from PIL import Image

import visiofirm
from visiofirm.config import get_settings
from visiofirm.errors import PluginIncomplete, StorageUnavailable
from visiofirm.plugins import registry
from visiofirm.services import kept_exports
from visiofirm.storage import BorrowedFiles, local_path

TAKEN = "the project already has a file with this name"


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    with media_site("mediastorage") as found:
        yield found


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Bucket:
    found = Bucket()
    monkeypatch.setattr(registry, "storage", found)
    return found


@pytest.fixture
def project(site: Site, bucket: Bucket, request: pytest.FixtureRequest) -> str:
    name = four_pictures(site, f"Names{abs(hash(request.node.name)) % 10**9}")
    bucket.alone()
    return name


# ---------------------------------------------------------------- borrowed files
@pytest.fixture
def held(bucket: Bucket, tmp_path: Path) -> list[Path]:
    paths = [tmp_path / f"{key}.bin" for key in "abc"]
    bucket.held = {str(path): b"x" * 100 for path in paths}
    return paths


def _working() -> list[Path]:
    root = get_settings().tmp_dir / "work"
    return list(root.iterdir()) if root.exists() else []


def test_borrowed_files_take_up_no_more_than_their_share(held, monkeypatch):
    monkeypatch.setattr(BorrowedFiles, "KEPT_BYTES", 200)
    with BorrowedFiles() as files:
        copies = [Path(files.path(path)) for path in held]
        assert [copy.name for copy in copies] == ["a.bin", "b.bin", "c.bin"]
        assert [copy.exists() for copy in copies] == [False, True, True]
        assert files.path(held[2]) == str(copies[2])
        [working] = {copy.parents[1] for copy in copies}
    assert not working.exists()


def test_borrowing_leaves_the_projects_folder_as_it_is(held, bucket):
    """Another process may put the file there, or be reading it: it is not this one's to remove."""
    first, second, third = held
    third.write_bytes(b"was here")
    with BorrowedFiles() as files:
        for path in held:
            files.path(path)
        assert [path.exists() for path in held] == [False, False, True]
        assert files.path(third) == str(third)
        first.write_bytes(b"put by another process")
        bucket.loses("b.bin")
        with BorrowedFiles() as others, pytest.raises(FileNotFoundError):
            others.path(second)
        second.write_bytes(b"put by another process")
    assert all(path.exists() for path in held)


def test_borrowers_do_not_meet(held):
    failed: list[Exception] = []

    def read() -> None:
        try:
            for _ in range(40):
                with BorrowedFiles() as files:
                    for path in held:
                        assert Path(files.path(path)).read_bytes() == b"x" * 100
        except Exception as exc:  # noqa: BLE001 - told below
            failed.append(exc)

    threads = [threading.Thread(target=read) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failed


def test_a_file_that_could_not_be_fetched_is_not_held(held, bucket, tmp_path):
    with BorrowedFiles() as files, pytest.raises(FileNotFoundError):
        files.path(tmp_path / "none.bin")
    bucket.down = True
    with BorrowedFiles() as files:
        with pytest.raises(StorageUnavailable):
            files.path(held[0])
        bucket.down = False
        assert Path(files.path(held[0])).is_file()
    assert Path(local_path(held[0])).is_file()


def test_a_picture_is_read_again_before_it_is_called_gone(site, project, bucket, monkeypatch):
    """Another process took the file away between finding it and opening it."""
    path = next(path for path in bucket.held if path.endswith("b.png"))
    Path(path).write_bytes(bucket.held[path])
    read = Path.read_bytes
    taken: list[Path] = []

    def once_too_late(self: Path) -> bytes:
        if str(self) == path and not taken:
            taken.append(self)
            self.unlink()
        return read(self)

    monkeypatch.setattr(Path, "read_bytes", once_too_late)
    answer = site.export(project)
    assert taken and "X-Missing-Files" not in answer.headers
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        name = next(name for name in archive.namelist() if name.endswith("b.png"))
        assert Image.open(io.BytesIO(archive.read(name))).size == (32, 24)


# ---------------------------------------------------------------- what a crash leaves
def _older(folder: Path, hours: float) -> None:
    then = time.time() - hours * 3600
    for path in (*folder.rglob("*"), folder):
        os.utime(path, (then, then))


def test_folders_of_dead_processes_are_removed_and_never_one_in_use(held):
    code = (
        "import os; from visiofirm.core.scratch import WorkingFolder; "
        "found = WorkingFolder(); (found.path / 'big.zip').write_bytes(b'x'); print(found.path, flush=True); "
        "{}"
    )
    env = {**os.environ, "VISIOFIRM_CACHE_DIR": str(get_settings().cache_dir)}

    def start(then: str) -> tuple[subprocess.Popen, Path]:
        run = subprocess.Popen(
            [sys.executable, "-c", code.format(then)],
            env=env, stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True,
        )  # fmt: skip
        return run, Path(run.stdout.readline().strip())

    dead, left = start("os._exit(1)")
    dead.wait()
    alive, used = start("input(); found.close()")
    legacy = get_settings().tmp_dir / "export-abcd"
    legacy.mkdir()
    bare = left.with_name("bare")
    bare.mkdir()
    with BorrowedFiles() as files:
        borrowed = Path(files.path(held[0]))
        kept_exports.sweep()
        assert not left.exists()  # its lock was taken before anything was put in it
        assert bare.exists()  # just made: its lock may be on the way
        for folder in (bare, used, borrowed.parent, legacy):
            _older(folder, 30)
        for folder in borrowed.parents:
            if folder.parent.name == "work":
                _older(folder, 30)
        kept_exports.sweep()
        assert not bare.exists() and not legacy.exists()
        assert used.exists() and borrowed.exists()
    alive.communicate("\n")


def test_a_file_system_without_locks_goes_by_age(monkeypatch):
    from visiofirm.core.scratch import WorkingFolder

    fcntl = pytest.importorskip("fcntl")

    def unsupported(*_args: object) -> None:
        raise OSError(45, "Operation not supported")

    monkeypatch.setattr(fcntl, "flock", unsupported)
    found = WorkingFolder()
    _older(found.path, 2)
    kept_exports.sweep()
    assert found.path.exists()
    _older(found.path, 30)
    kept_exports.sweep()
    assert not found.path.exists()


def test_an_export_leaves_no_folder(site, project):
    before = set(_working())
    assert site.export(project).status_code == 200
    assert site.export(project, images=["none.png"]).status_code == 400
    deadline = time.time() + 5  # the folder goes once the answer is sent
    while set(_working()) - before and time.time() < deadline:
        time.sleep(0.02)
    assert set(_working()) <= before and not list(get_settings().tmp_dir.glob("export-*"))


def test_a_download_that_is_broken_off_leaves_no_folder(site, project):
    """The server lives on and holds the folder's lock, so no sweep would ever remove it."""
    from visiofirm.api.v1.exports import _built

    def archive(folder: Path) -> Path:
        with zipfile.ZipFile(folder / "big.zip", "w") as made:
            made.writestr("a", b"x" * 1000)
        return folder / "big.zip"

    async def gone(message: dict) -> None:
        raise OSError("the client has gone")

    async def silent() -> dict:
        return await asyncio.Future()

    async def broken_off() -> None:
        answer = await _built(archive)
        scope = {"type": "http", "method": "GET", "headers": []}
        with pytest.raises(OSError, match="gone"):
            await answer(scope, silent, gone)

    async def cancelled() -> None:
        started = threading.Event()

        def slow(folder: Path) -> Path:
            started.set()
            time.sleep(0.2)
            return archive(folder)

        waiting = asyncio.create_task(_built(slow))
        await asyncio.to_thread(started.wait)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting

    before = set(_working())
    asyncio.run(broken_off())
    asyncio.run(cancelled())
    assert set(_working()) <= before


# ---------------------------------------------------------------- the plugin
def test_the_server_does_not_start_with_a_storage_that_lacks_a_method(monkeypatch):
    monkeypatch.setattr(visiofirm, "create_app", visiofirm.create_app)  # the import below hides the function
    from visiofirm.create_app import plugins_running

    class Older:
        def fetch(self, path: str) -> None: ...
        def upload(self, path: str) -> None: ...
        def delete(self, path: str) -> None: ...

    stopped: list[bool] = []
    monkeypatch.setattr(registry, "startup", [lambda app: setattr(registry, "storage", Older())])
    monkeypatch.setattr(registry, "shutdown", [lambda app: stopped.append(True)])
    monkeypatch.setattr(registry, "storage", None)
    with pytest.raises(PluginIncomplete, match=r"plugin test_media_storage .* lacks fetch_to\(\)"):
        with plugins_running(FastAPI()):
            raise AssertionError("it started")
    assert stopped == [True]


def test_a_name_as_long_as_names_may_be_is_fetched(bucket, tmp_path):
    path = tmp_path / ("x" * 251 + ".png")
    bucket.held = {str(path): b"x"}
    assert Path(local_path(path)).read_bytes() == b"x"
