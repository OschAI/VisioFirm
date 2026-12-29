"""The first requests a server answers may come together: what it loads on first use is loaded once, for all."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from tests import webhooking
from tests.webhooking import new_project
from visiofirm import annotypes, config, plugins
from visiofirm.db import engine

pytestmark = pytest.mark.slow
install = webhooking.install

AT_ONCE = 12
SERVER = "import uvicorn, visiofirm; uvicorn.run(visiofirm.create_app(), host='127.0.0.1', port=0)"


def _together(call) -> list:
    """What ``call`` answers on each of several threads that start at the same moment."""
    ready = threading.Barrier(AT_ONCE)

    def one(number: int):
        ready.wait()
        return call(number)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, range(AT_ONCE)))


def test_the_first_saves_of_a_new_server_all_succeed(install, tmp_path):
    folder = new_project(install["client"])
    with (tmp_path / "server.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-c", SERVER],
            cwd=Path(annotypes.__file__).parents[2],
            env=dict(os.environ),
            stdout=log,
            stderr=log,
        )
    try:
        deadline = time.monotonic() + 90
        while not (running := re.search(r"running on (http://\S+)", Path(log.name).read_text())):
            assert server.poll() is None and time.monotonic() < deadline, log.name
            time.sleep(0.1)
        base = f"{running[1]}/api/v1"
        headers = {"Authorization": install["client"].headers["Authorization"]}
        body = {"annotations": [{"label": "car", "bbox": [2, 2, 10, 10]}]}

        def save(_: int) -> tuple[int, str]:
            url = f"{base}/projects/{folder}/images/im0.png/annotations"
            answer = httpx.put(url, json=body, headers=headers, timeout=60)
            return answer.status_code, "" if answer.is_success else answer.text

        assert Counter(_together(save)) == {(200, ""): AT_ONCE}
    finally:
        server.terminate()
        server.wait(30)


def test_the_last_thing_a_server_says_is_an_address_that_opens(tmp_path):
    with socket.socket() as free:
        free.bind(("0.0.0.0", 0))
        port = free.getsockname()[1]
    command = [
        sys.executable,
        "-m",
        "visiofirm",
        "serve",
        "--no-browser",
        "--host",
        "0.0.0.0",
        "--port",
        str(port),
    ]
    with (tmp_path / "server.log").open("w") as log:
        server = subprocess.Popen(command, env=dict(os.environ), stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 90
        while "VisioFirm running on" not in (said := Path(log.name).read_text()):
            assert server.poll() is None and time.monotonic() < deadline, said
            time.sleep(0.1)
        assert re.findall(r"http://\S+", said.partition("github.com")[0])[-1] == f"http://localhost:{port}"
        assert httpx.get(f"http://localhost:{port}/api/v1/health", timeout=10).status_code == 200
    finally:
        server.terminate()
        server.wait(30)


def test_every_first_caller_gets_all_the_annotation_types(monkeypatch):
    known = set(annotypes._load())
    fill = annotypes._fill

    def slowly() -> None:
        time.sleep(0.1)
        assert "box" not in annotypes._load()  # a plugin asking while it loads is not kept waiting
        fill()

    monkeypatch.setattr(annotypes, "_types", {})
    monkeypatch.setattr(annotypes, "_loaded", False)
    monkeypatch.setattr(annotypes, "_fill", slowly)
    assert all(set(found) == known for found in _together(lambda _: annotypes._load()))


def test_plugins_are_registered_once_and_before_anyone_reads_them(monkeypatch):
    asked: list[int] = []

    def slowly() -> None:
        time.sleep(0.1)
        asked.append(1)

    monkeypatch.setattr(plugins, "_loaded", False)
    monkeypatch.setattr(plugins, "_register_all", slowly)
    assert all(_together(lambda _: plugins.load_plugins() and bool(asked)))
    assert asked == [1]


def test_the_first_callers_share_one_database_engine(install):
    engine.dispose()
    assert len(set(map(id, _together(lambda _: engine.get_engine())))) == 1


def test_the_first_callers_agree_on_the_signing_key(tmp_path):
    settings = config.Settings(cache_dir=tmp_path, secret_key=None)
    found = set(_together(lambda _: settings.resolve_secret_key()))
    assert found == {settings.secret_key_file.read_text()}
