"""The first requests a server answers may come together: what it loads on first use is loaded once, for all."""

from __future__ import annotations

import os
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

from tests import test_webhooks
from tests.test_webhooks import _project
from visiofirm import annotypes, config, plugins
from visiofirm.db import engine

pytestmark = pytest.mark.slow
install = test_webhooks.install

AT_ONCE = 12
SERVER = (
    "import sys, uvicorn, visiofirm; "
    "uvicorn.run(visiofirm.create_app(), host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')"
)


def _together(call) -> list:
    """What ``call`` answers on each of several threads that start at the same moment."""
    ready = threading.Barrier(AT_ONCE)

    def one(number: int):
        ready.wait()
        return call(number)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, range(AT_ONCE)))


def test_the_first_saves_of_a_new_server_all_succeed(install, tmp_path):
    folder = _project(install["client"])
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with (tmp_path / "server.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-c", SERVER, str(port)],
            cwd=Path(annotypes.__file__).parents[2],
            env=dict(os.environ),
            stdout=log,
            stderr=log,
        )
    try:
        base = f"http://127.0.0.1:{port}/api/v1"
        deadline = time.monotonic() + 90
        while True:
            try:
                httpx.get(f"{base}/health").raise_for_status()
                break
            except httpx.HTTPError:
                assert server.poll() is None and time.monotonic() < deadline, log.name
                time.sleep(0.1)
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
