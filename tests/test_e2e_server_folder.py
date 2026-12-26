"""The browser tests' server, started by hand, leaves a person's own data alone."""

import os
import random
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def _two_free_ports() -> int:
    """Below those that systems hand out by themselves: another program would get one before the server is up."""
    while True:
        port = random.randrange(20_000, 32_000)
        with socket.socket() as first, socket.socket() as second:
            try:
                first.bind(("127.0.0.1", port))
                second.bind(("127.0.0.1", port + 1))
            except OSError:
                continue
            return port


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="the default folder is found through HOME here")
def test_the_server_started_by_hand_seeds_a_folder_of_its_own(tmp_path):
    home, temporary = tmp_path / "home", tmp_path / "tmp"
    home.mkdir()
    temporary.mkdir()
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("VISIOFIRM_", "XDG_"))}
    env = {
        **kept,
        "HOME": str(home),
        "TMPDIR": str(temporary),
        "E2E_PORT": str(_two_free_ports()),
        "PYTHONPATH": str(ROOT),
    }
    log = tmp_path / "server.log"
    with log.open("w") as out:
        server = subprocess.Popen(
            [sys.executable, "tests/e2e/serve.py"], cwd=ROOT, env=env, stdout=out, stderr=out
        )
        try:
            deadline = time.monotonic() + 120
            while "READY " not in log.read_text() and server.poll() is None and time.monotonic() < deadline:
                time.sleep(0.2)
        finally:
            server.terminate()
            server.wait(timeout=30)
    assert "READY " in log.read_text(), log.read_text()[-2000:]
    assert not list(home.rglob("visiofirm_cache"))
    assert list(temporary.glob("vf-e2e-cache-*/visiofirm.db"))
