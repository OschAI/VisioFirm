"""Asked twice for the same file, as a browser does after a time-out, an upload is assembled once."""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import visiofirm
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.config import get_settings
from visiofirm.core.locks import hold
from visiofirm.services import assembling, uploads
from visiofirm.services.uploads import UploadArea

PARTS = [bytes([number]) * 4096 for number in range(4)]
WHOLE = b"".join(PARTS)
ID = "clip-1"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    init_db()
    create_user("As", "Sembler", "assembler", "as@sembler.test", "pw-long-enough", "acme")
    found = get_user_by_username("assembler")
    assert found is not None
    headers = {"Authorization": f"Bearer {generate_api_key(found.id)}"}
    with TestClient(visiofirm.create_app(), headers=headers) as client:
        yield client


@pytest.fixture
def area(client) -> Path:
    upload_id = client.post("/api/v1/uploads").json()["upload_id"]
    _send(client, upload_id, PARTS)
    return get_settings().uploads_dir / upload_id


def _send(client: TestClient, upload_id: str, parts: list[bytes]) -> None:
    for number, part in enumerate(parts):
        sent = client.put(
            f"/api/v1/uploads/{upload_id}/chunks",
            data={"file_id": ID, "chunk_index": number, "filename": "clip.mp4"},
            files={"chunk": part},
        )
        assert sent.status_code == 200, sent.text


def _assemble(client: TestClient, area: Path, checksum: str | None = None) -> httpx.Response:
    asked = {"file_id": ID, "filename": "clip.mp4", "total_chunks": len(PARTS)}
    if checksum is not None:
        asked["checksum"] = checksum
    return client.post(f"/api/v1/uploads/{area.name}/files", data=asked)


@pytest.fixture
def slow(monkeypatch) -> threading.Event:
    """The first to read the second part waits until it may go on."""
    go_on, first = threading.Event(), threading.Lock()
    read = Path.read_bytes

    def waiting(path: Path) -> bytes:
        if path.name == "chunk-000001" and first.acquire(blocking=False):
            go_on.wait(20)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", waiting)
    return go_on


def test_the_second_gets_the_answer_of_the_first(client, area, slow):
    with ThreadPoolExecutor(2) as both:
        first = both.submit(_assemble, client, area)
        second = both.submit(_assemble, client, area)
        threading.Timer(0.5, slow.set).start()
        answers = [first.result(20), second.result(20)]
    assert [a.status_code for a in answers] == [200, 200], [a.text for a in answers]
    assert answers[0].json() == answers[1].json() == {"filename": "clip.mp4", "size": len(WHOLE)}
    assert (area / "clip.mp4").read_bytes() == WHOLE


def test_who_does_not_wait_that_long_is_told_and_nothing_half_written_shows(client, area, slow, monkeypatch):
    monkeypatch.setattr(assembling, "WAITS", 0.2)
    with ThreadPoolExecutor(2) as both:
        asked = [both.submit(_assemble, client, area) for _ in range(2)]
        threading.Timer(1.5, slow.set).start()
        while not any(done.done() for done in asked):
            pass
        assert client.get(f"/api/v1/uploads/{area.name}").json()["files"] == {}
        answers = sorted((done.result(20) for done in asked), key=lambda a: a.status_code)
    assert [a.status_code for a in answers] == [200, 409]
    assert "being assembled" in answers[1].json()["detail"]
    assert (area / "clip.mp4").read_bytes() == WHOLE


def test_asked_again_later_it_says_the_same(client, area):
    first = _assemble(client, area)
    again = _assemble(client, area)
    assert (first.status_code, again.status_code) == (200, 200)
    assert first.json() == again.json()
    assert client.get(f"/api/v1/uploads/{area.name}").json()["pending_chunks"] == {}


def test_a_file_damaged_on_the_way_can_be_sent_again(client, area):
    right = hashlib.md5(WHOLE).hexdigest()
    (area / f".chunks-{ID}" / "chunk-000002").write_bytes(b"damaged")
    refused = _assemble(client, area, checksum=right)
    assert refused.status_code == 400 and "corrupted" in refused.text
    assert not (area / "clip.mp4").exists()
    _send(client, area.name, PARTS)
    assert _assemble(client, area, checksum=right).status_code == 200
    assert (area / "clip.mp4").read_bytes() == WHOLE


def test_a_chunk_that_does_not_fit_the_disk_is_not_kept(client, area, monkeypatch):
    usage = shutil.disk_usage(area)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage._replace(free=1))
    sent = client.put(
        f"/api/v1/uploads/{area.name}/chunks", data={"file_id": ID, "chunk_index": 7}, files={"chunk": b"xy"}
    )
    assert sent.status_code == 507, sent.text
    assert not (area / f".chunks-{ID}" / "chunk-000007").exists()


def test_other_content_under_the_same_id_is_assembled_anew(client, area):
    assert _assemble(client, area).json()["size"] == len(WHOLE)
    _send(client, area.name, [b"x"] * len(PARTS))
    assert _assemble(client, area).json()["size"] == len(PARTS)


# Another server's process, as slow as can be: it says when it is in the middle, and stays there.
STUCK = """
import sys, time
from pathlib import Path
from visiofirm.services import assembling, uploads
from visiofirm.services.uploads import UploadArea

read = Path.read_bytes

def stuck(path):
    if path.name == "chunk-000002":
        print("in the middle", flush=True)
        time.sleep(60)
    return read(path)

Path.read_bytes = stuck
area = Path(sys.argv[1])
assembling.assemble(area / ".chunks-clip-1", area / "clip.mp4", total=4, checksum=None)
"""


@pytest.fixture
def stuck(area) -> Iterator[subprocess.Popen[str]]:
    with subprocess.Popen(
        [sys.executable, "-c", STUCK, str(area)], stdout=subprocess.PIPE, text=True
    ) as other:
        assert other.stdout is not None and other.stdout.readline() == "in the middle\n"
        yield other
        other.kill()


def test_what_a_killed_server_left_is_taken_up_again_and_a_living_one_is_not(
    client, area, stuck, monkeypatch
):
    monkeypatch.setattr(assembling, "WAITS", 0.3)
    assert _assemble(client, area).status_code == 409, "it lives, however slow it is"
    stuck.kill()
    stuck.wait()
    monkeypatch.setattr(assembling, "WAITS", 30)
    with ThreadPoolExecutor(2) as both:
        answers = [done.result(20) for done in [both.submit(_assemble, client, area) for _ in range(2)]]
    assert [a.status_code for a in answers] == [200, 200], [a.text for a in answers]
    assert (area / "clip.mp4").read_bytes() == WHOLE
    assert client.get(f"/api/v1/uploads/{area.name}").json()["pending_chunks"] == {}


def test_chunks_sent_anew_after_a_kill_are_the_ones_that_count(client, area, stuck):
    stuck.kill()
    stuck.wait()
    _send(client, area.name, [b"x"] * len(PARTS))
    assert _assemble(client, area).json()["size"] == len(PARTS)


def test_without_file_locks_it_works_and_takes_nothing_over(client, area, monkeypatch):
    def none(_: object) -> bool:
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(assembling, "hold", none)
    (area / f".chunks-{ID}").rename(area / f".assembling-.chunks-{ID}")
    refused = _assemble(client, area)
    assert refused.status_code == 409 and "discard" in refused.json()["detail"].lower()
    (area / f".assembling-.chunks-{ID}").rename(area / f".chunks-{ID}")
    assert _assemble(client, area).status_code == 200


def test_asked_again_with_another_checksum_or_without_the_file_it_is_refused(client, area):
    right = hashlib.md5(WHOLE).hexdigest()
    assert _assemble(client, area).status_code == 200
    assert _assemble(client, area, checksum=right).status_code == 200
    other = _assemble(client, area, checksum=hashlib.md5(b"other").hexdigest())
    assert other.status_code == 400 and "corrupted" in other.text
    (area / "clip.mp4").unlink()
    gone = _assemble(client, area)
    assert gone.status_code == 400 and "incomplete" in gone.text


def test_an_upload_discarded_this_very_moment_is_not_there(client, area, monkeypatch):
    """The folder goes after it was seen, and before its owner is read."""
    belongs = UploadArea._belongs_to

    def late(self: UploadArea, user_id: int) -> bool:
        self.discard()
        return belongs(self, user_id)

    monkeypatch.setattr(UploadArea, "_belongs_to", late)
    monkeypatch.setattr(uploads, "is_admin", lambda _: False)
    assert client.delete(f"/api/v1/uploads/{area.name}").status_code == 404
    assert not area.exists()


def _as_on_windows(monkeypatch: pytest.MonkeyPatch, area: Path) -> None:
    """A folder is not moved while a file in it is open, nor is that file removed."""
    lock = area / f".lock-.chunks-{ID}"
    rename, rmtree = Path.rename, shutil.rmtree

    def is_open(path: Path) -> bool:
        if path != area or not lock.exists():
            return False
        with lock.open("ab") as asked:
            return not hold(asked)

    def renamed(path: Path, target: Path) -> Path:
        if is_open(path):
            raise PermissionError(errno.EACCES, "Access is denied", str(path))
        return rename(path, target)

    def removed(path: Path, **how: bool) -> None:
        for inner in [one for one in area.iterdir() if one != lock] if is_open(path) else [path]:
            inner.unlink() if inner.is_file() else rmtree(inner, **how)

    monkeypatch.setattr(Path, "rename", renamed)
    monkeypatch.setattr(shutil, "rmtree", removed)


@pytest.mark.parametrize("keeps_open_files", [False, True])
def test_an_upload_discarded_while_it_is_assembled_or_sent_does_not_come_back(
    client, area, monkeypatch, keeps_open_files
):
    """What came back would have no owner, and would be the next one's who asks for it."""
    if keeps_open_files:
        _as_on_windows(monkeypatch, area)
    read = Path.read_bytes

    def late(path: Path) -> bytes:
        if path.name == "chunk-000001":
            assert client.delete(f"/api/v1/uploads/{area.name}").status_code == 204
            assert client.get(f"/api/v1/uploads/{area.name}").status_code == 404
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", late)
    assert _assemble(client, area).status_code == 404
    assert not area.exists()
    staged = client.post("/api/v1/uploads").json()["upload_id"]
    opened = UploadArea.open

    def gone(upload_id: str, user_id: int) -> UploadArea:
        found = opened(upload_id, user_id)
        found.discard()
        return found

    monkeypatch.setattr(UploadArea, "open", gone)
    sent = client.put(
        f"/api/v1/uploads/{staged}/chunks", data={"file_id": ID, "chunk_index": 0}, files={"chunk": b"x"}
    )
    assert sent.status_code == 404 and not (area.parent / staged).exists()


def test_a_file_that_uploads_for_longer_than_an_hour_is_not_swept(client: TestClient, area: Path) -> None:
    """Somebody else starts an upload meanwhile. The one that nobody sends to any more goes."""
    long_ago = time.time() - uploads.STALE_AFTER_SECONDS - 60
    _send(client, abandoned := client.post("/api/v1/uploads").json()["upload_id"], PARTS[:1])
    for path in (area, area.with_name(abandoned)):
        os.utime(path, (long_ago, long_ago))
    _send(client, area.name, PARTS)
    assert client.post("/api/v1/uploads").status_code == 201
    assert _assemble(client, area).json()["size"] == len(WHOLE)
    assert not area.with_name(abandoned).exists()
