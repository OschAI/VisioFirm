"""A server and somebody signed in to it, for tests that run ``visiofirm`` as a person or a script does."""

from __future__ import annotations

import io
import signal
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest
from live_server import serving
from PIL import Image

import visiofirm
from visiofirm import Client
from visiofirm.accounts import administrators
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.cli import main


class Said(NamedTuple):
    code: int
    out: str
    err: str


Run = Callable[..., Said]


class Server(NamedTuple):
    url: str
    key: str


@pytest.fixture(autouse=True)
def ctrl_c() -> Iterator[None]:
    """Heard here and by the processes a test starts, also when a shell started pytest with ``&``."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


@pytest.fixture(scope="module")
def server() -> Iterator[Server]:
    init_db()
    create_user("Com", "Mander", "commander", "commander@test.local", "command-secret", "acme")
    account = get_user_by_username("commander")
    assert account is not None
    before = administrators.admins()
    administrators.set_admins({*before, account.id})
    with serving(visiofirm.create_app()) as url:
        yield Server(url, generate_api_key(account.id))
    if before:  # an install keeps at least one
        administrators.set_admins(before)


@pytest.fixture
def sdk(server: Server) -> Iterator[Client]:
    with Client(server.url, api_key=server.key) as client:
        yield client


@pytest.fixture
def alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Run:
    """Runs a command in a folder of its own, signed in nowhere and without a terminal."""
    for name in ("URL", "API_KEY", "TOKEN"):
        monkeypatch.delenv(f"VISIOFIRM_{name}", raising=False)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.chdir(tmp_path)

    def call(*argv: str, stdin: str = "") -> Said:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        capsys.readouterr()
        try:
            code = main([*argv])
        except SystemExit as ended:
            assert isinstance(ended.code, int)
            code = ended.code
        printed = capsys.readouterr()
        return Said(code, printed.out, printed.err)

    return call


@pytest.fixture
def run(alone: Run, server: Server, monkeypatch: pytest.MonkeyPatch) -> Run:
    """The same, signed in to the server."""
    monkeypatch.setenv("VISIOFIRM_URL", server.url)
    monkeypatch.setenv("VISIOFIRM_API_KEY", server.key)
    return alone


def pictures(folder: Path, count: int = 3) -> str:
    """A folder with ``count`` pictures, p0.png and on."""
    folder.mkdir(exist_ok=True)
    rng = np.random.default_rng(1)
    for i in range(count):
        Image.fromarray(rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)).save(folder / f"p{i}.png")
    return str(folder)
