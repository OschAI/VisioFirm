"""Ctrl-C leaves nothing half done: what was there stays, or what was begun is finished."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import httpx
import pytest

from tests.commands.conftest import Run, pictures
from visiofirm import Client, Job, Project
from visiofirm.cli import settings_file, sign_in
from visiofirm.config import get_settings
from visiofirm.db.organisations import get_organisation_store
from visiofirm.observability import bundle
from visiofirm.sdk.config import Credentials


def _ctrl_c(*args: object, **kwargs: object) -> NoReturn:
    raise KeyboardInterrupt


@pytest.fixture
def project(sdk: Client, tmp_path: Path) -> Project:
    name = f"Cut{time.time_ns()}"
    photos = pictures(tmp_path / "photos")
    made = sdk.create_project(name, setup_type="Bounding Box", classes=["cat"], files=[photos])
    made.save_annotations("p0.png", [{"label": "cat", "bbox": [5, 5, 30, 30]}])
    return made


def _files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("at", ["export", "version_status"])
def test_a_clone_that_is_stopped_is_not_there(
    run: Run, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(Project, at, _ctrl_c)
        assert run("clone", project.name, "mine").code == 130
    assert not (tmp_path / "mine").exists()
    (tmp_path / "mine").mkdir()  # an empty folder that was there stays, empty
    with monkeypatch.context() as cut:
        cut.setattr(Project, at, _ctrl_c)
        assert run("clone", project.name, "mine").code == 130
    assert [*(tmp_path / "mine").iterdir()] == []
    assert run("clone", project.name, "mine").code == 0


def test_a_clone_of_nothing_leaves_nothing(run: Run, tmp_path: Path) -> None:
    assert run("clone", "NoSuchProject", "deep/mine").code == 1
    assert not (tmp_path / "deep" / "mine").exists()


@pytest.mark.parametrize(
    "broken", [_ctrl_c, lambda *_, **__: (_ for _ in ()).throw(OSError(28, "Disk full"))]
)
def test_a_pull_that_is_stopped_leaves_the_clone_as_it_was(
    run: Run,
    project: Project,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    broken: Callable[..., None],
) -> None:
    assert run("clone", project.name, "mine").code == 0
    monkeypatch.chdir(tmp_path / "mine")
    before = _files(tmp_path / "mine")
    with monkeypatch.context() as cut:
        cut.setattr(zipfile.ZipFile, "extractall", broken)
        assert run("pull", "--format", "COCO").code == (130 if broken is _ctrl_c else 1)
    assert _files(tmp_path / "mine") == before
    assert run("pull", "--format", "COCO").code == 0
    assert _files(tmp_path / "mine") != before


def test_a_swap_that_fails_puts_the_old_files_back(
    run: Run, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run("clone", project.name, "mine").code == 0
    before = _files(tmp_path / "mine")
    monkeypatch.chdir(tmp_path / "mine")
    rename, moved = Path.rename, []

    def failing(path: Path, target: Path) -> Path:
        moved.append(path)
        if len(moved) == 2:
            raise PermissionError(13, "Permission denied", str(path))
        return rename(path, target)

    with monkeypatch.context() as cut:
        cut.setattr(Path, "rename", failing)
        assert run("pull", "--format", "COCO").code == 1
    assert _files(tmp_path / "mine") == before


def test_a_clone_that_cannot_be_recorded_leaves_what_others_put_there(
    run: Run, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clone's own file is written before its pictures are moved, and only what the clone made is removed."""
    write = Path.write_text

    def full(path: Path, text: str, **how: str) -> int:
        if ".visiofirm" in path.parts:
            write(tmp_path / "mine" / "notes.txt", "of somebody else", encoding="utf-8")
            raise OSError(28, "No space left on device", str(path))
        return write(path, text, **how)

    with monkeypatch.context() as cut:
        cut.setattr(Path, "write_text", full)
        assert run("clone", project.name, "mine").code == 1
    assert _files(tmp_path / "mine") == {"notes.txt": b"of somebody else"}


def test_a_job_that_is_waited_for_is_cancelled(
    run: Run, project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancelled = []
    monkeypatch.setattr(Job, "wait", _ctrl_c)
    monkeypatch.setattr(Job, "cancel", lambda job: cancelled.append(job.id))
    ended = run("bulk", "split", "--all", "--set", "split=val", "--project", project.name)
    assert ended.code == 130 and len(cancelled) == 1 and "cancelled" in ended.err


def test_a_token_that_was_not_stored_is_revoked(
    alone: Run, server: tuple[str, str], sdk: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Credentials, "save", _ctrl_c)
    sign_in = ("login", server[0], "--username", "commander", "--password-stdin")
    before = {token.id for token in sdk.tokens() if not token.revoked}
    assert alone(*sign_in, stdin="command-secret\n").code == 130
    assert {token.id for token in sdk.tokens() if not token.revoked} == before


def test_an_upload_that_is_stopped_says_how_to_carry_on(
    run: Run, sdk: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photos = pictures(tmp_path / "photos")
    with monkeypatch.context() as cut:
        cut.setattr(Client, "upload", _ctrl_c)
        ended = run("uploads", "send", photos)
    assert ended.code == 130 and "--resume" in ended.err
    upload_id = ended.err.split("--resume ")[1].split()[0]
    assert json.loads(run("uploads", "send", photos, "--resume", upload_id, "--json").out)["stored"] == 3


def test_settings_are_written_whole_and_for_their_owner_only(
    alone: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path / "cache"))
    assert alone("config", "set", "port=9100").code == 0
    path = settings_file.managed_config_file()
    before = path.read_text(encoding="utf-8")
    with monkeypatch.context() as cut:
        cut.setattr(Path, "replace", _ctrl_c)
        assert alone("config", "set", "port=9200").code == 130
    assert path.read_text(encoding="utf-8") == before
    assert {p.name for p in path.parent.iterdir()} == {path.name, f"{path.name}.lock"}
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_what_is_written_whole_can_be_synced_on_windows(
    alone: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It syncs no file that is open for reading only, and neither can such a file be written to."""
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(os, "fsync", lambda file: os.write(file, b""))
    ended = alone("config", "set", "port=9100")
    assert ended.code == 0, ended.err


def test_a_support_bundle_is_whole_or_not_there(
    alone: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bundle, "about", _ctrl_c)
    assert alone("support-bundle", "-o", "bundle.zip").code == 130
    assert [*tmp_path.glob("bundle*")] == []


@pytest.mark.skipif(os.name == "nt", reason="sends a signal")
def test_a_project_is_deleted_to_the_end(run: Run, project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    remove = shutil.rmtree

    def interrupted(path: Path, **how: bool) -> None:
        os.kill(os.getpid(), signal.SIGINT)
        remove(path, **how)

    monkeypatch.setattr(shutil, "rmtree", interrupted)
    root = get_settings().projects_dir / project.name
    assert root.exists()
    assert run("projects", "delete", project.name, "--yes").code == 130
    assert not root.exists() and get_organisation_store().project_record(project.name) is None


def _served(folder: Path, number: signal.Signals) -> tuple[int, str]:
    """How a server that is up ends on this signal, and what it said."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "visiofirm", "serve", "--no-browser", "--port", str(port)],
        env={**os.environ, "VISIOFIRM_CACHE_DIR": str(folder), "VISIOFIRM_DATABASE_URL": ""},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                httpx.get(f"http://127.0.0.1:{port}/api/v1/health")
                break
            except httpx.TransportError:
                time.sleep(0.2)
        server.send_signal(number)
        _, said = server.communicate(timeout=30)
    finally:
        server.kill()
    return server.returncode, said


@pytest.mark.slow
@pytest.mark.skipif(os.name == "nt", reason="sends a signal")
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_how_a_server_is_stopped_is_no_failure(tmp_path: Path, name: str) -> None:
    code, said = _served(tmp_path, signal.Signals[name])
    assert code == 0 and "Traceback" not in said and "Application shutdown complete" in said


def test_what_an_interrupted_call_adds_is_printed(alone: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(url: str) -> NoReturn:
        interrupt = KeyboardInterrupt()
        interrupt.add_note("Upload 5f0c is kept: resume it by its id")
        raise interrupt

    monkeypatch.setattr(sign_in, "address", stopped)
    ended = alone("login", "http://127.0.0.1:9", "--token", "x")
    assert ended.code == 130 and "Upload 5f0c is kept" in ended.err


@pytest.mark.skipif(os.name == "nt", reason="sends a signal")
def test_ctrl_c_while_the_commands_load_is_a_line() -> None:
    """Loading them takes a second or two, in which somebody notices the wrong word."""
    code = (
        "import os, signal, sys\n"
        "class Cut:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'visiofirm.cli.clones': os.kill(os.getpid(), signal.SIGINT)\n"
        "sys.meta_path.insert(0, Cut())\n"
        "sys.argv = ['visiofirm', 'status']\n"
        "from visiofirm.cli import main\n"
        "sys.exit(main())\n"
    )
    ended = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert (ended.returncode, ended.stderr) == (130, "✗ Stopped\n")


def test_a_terminal_that_cannot_show_a_tick_is_no_failure(tmp_path: Path) -> None:
    ended = subprocess.run(
        [sys.executable, "-m", "visiofirm", "config", "set", "port=9000"],
        env={**os.environ, "VISIOFIRM_CACHE_DIR": str(tmp_path), "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
        timeout=60,
    )
    assert (ended.returncode, ended.stderr) == (0, b"")
    assert b"? VISIOFIRM_PORT = 9000" in ended.stdout
