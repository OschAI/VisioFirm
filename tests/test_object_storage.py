"""Pictures the editor asks for while the media lives in a plugin's object storage."""

from __future__ import annotations

import asyncio
import io
import threading
from collections.abc import Sequence
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import visiofirm
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, init_db
from visiofirm.db.repository import ProjectRepository
from visiofirm.plugins import registry

PICTURE = "/projects/Shown/images/p.png"


def _in_a_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


class Bucket:
    """A storage holding one file, which this server never opened."""

    def __init__(self, kept: Path) -> None:
        self.kept = kept
        self.asked: list[str] = []
        self.on_the_event_loop: list[bool] = []
        self.failure: Exception | None = None

    def fetch_to(self, path: str, target: str) -> None:
        self.asked.append(Path(path).name)
        self.on_the_event_loop.append(_in_a_loop())
        if self.failure is not None:
            raise self.failure
        if Path(path).name != self.kept.name:
            raise FileNotFoundError(path)
        Path(target).write_bytes(self.kept.read_bytes())

    def path(self) -> Path:
        return project_root("Shown") / "images" / self.kept.name

    def upload(self, path: str) -> None: ...

    def delete_many(self, paths: Sequence[str]) -> dict[str, str]:
        return {}


def _browser(app, name: str) -> TestClient:
    create_user("Obj", "Store", name, f"{name}@storage.test", "pw", name)
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/auth/login", data={"identifier": name, "password": "pw"}, follow_redirects=False)
    return client


@pytest.fixture(scope="module")
def browsers():
    init_db()
    app = visiofirm.create_app()
    with TestClient(app):
        owner = _browser(app, "storeowner")
        body = {"name": "Shown", "setup_type": "Bounding Box", "classes": ["a"]}
        assert owner.post("/api/v1/projects", json=body).status_code == 201
        buffer = io.BytesIO()
        Image.new("RGB", (32, 24), (200, 30, 30)).save(buffer, "PNG")
        files = [("files", ("p.png", buffer.getvalue(), "image/png"))]
        assert owner.post("/api/v1/projects/Shown/images", files=files).json()["added"] == 1
        yield owner, _browser(app, "storestranger")


@pytest.fixture
def bucket(browsers, monkeypatch, tmp_path) -> Bucket:
    image = Path(ProjectRepository.open(project_root("Shown")).images.all()[0].path)
    kept = tmp_path / image.name
    if image.is_file():
        kept.write_bytes(image.read_bytes())
        image.unlink()
    found = Bucket(kept)
    monkeypatch.setattr(registry, "storage", found)
    yield found
    image.write_bytes(kept.read_bytes())


def test_the_editor_gets_a_picture_that_only_the_storage_has(browsers, bucket):
    owner, _ = browsers
    assert owner.get(PICTURE).status_code == 200
    assert owner.get(PICTURE).status_code == 200 and bucket.asked == ["p.png"]  # kept from then on


def test_a_file_the_storage_does_not_have_is_not_found(browsers, bucket):
    owner, _ = browsers
    assert owner.get("/projects/Shown/images/none.png").status_code == 404
    assert owner.get("/projects/Shown").status_code == 404 and bucket.asked == ["none.png"]
    assert owner.get(f"/projects/Shown/images/{'x' * 400}.png").status_code == 404


@pytest.mark.parametrize(
    "failure", [ConnectionError("s3.internal refused"), RuntimeError("AccessDenied: key")]
)
def test_an_outage_of_the_storage_is_not_a_missing_file(browsers, bucket, failure):
    owner, _ = browsers
    bucket.failure = failure
    answer = owner.get(PICTURE)
    assert answer.status_code == 503 and answer.json()["error"] == "storage_unavailable"
    assert answer.headers["Retry-After"] == "5" and str(failure) not in answer.text


def test_a_stranger_learns_nothing_and_has_nothing_fetched(browsers, bucket):
    _, stranger = browsers
    answers = [
        stranger.get(path) for path in (PICTURE, "/projects/Shown/images/none.png", "/projects/None/a.png")
    ]
    assert [answer.status_code for answer in answers] == [404] * 3
    assert {answer.json()["detail"] for answer in answers} == {"File not found"}
    assert bucket.asked == []


def test_fetching_leaves_the_event_loop_free(browsers, bucket):
    owner, _ = browsers
    assert owner.get(PICTURE).status_code == 200
    assert bucket.on_the_event_loop == [False]


OF_IT = "/api/v1/projects/Shown/images/p.png"
ASKS = {
    "picture": ("GET", PICTURE, None),
    "thumbnail": ("GET", f"{OF_IT}/thumbnail", None),
    "render": ("GET", f"{OF_IT}/render", None),
    "click": ("POST", f"{OF_IT}/segment", {"points": [[4, 4]], "labels": [1]}),
    "prepare": ("POST", f"{OF_IT}/segment/prepare", {}),
    "detect": ("POST", f"{OF_IT}/detect", {}),
    "depth": ("POST", f"{OF_IT}/depth", {}),
    "box": ("POST", f"{OF_IT}/box3d", {"x": 1, "y": 1, "width": 9, "height": 9}),
}
TOOL = {"arguments": {"project": "Shown", "image": "p.png"}}


@pytest.mark.parametrize("ask", [*ASKS.values(), ("POST", "/api/v1/agent/tools/view_image", TOOL)])
def test_a_storage_that_hangs_holds_up_nobody_else(browsers, bucket, monkeypatch, ask):
    """A picture on disk waited behind those being fetched, and the rest took every thread there is."""
    owner, _ = browsers
    root = project_root("Shown")
    (root / "images" / "here.png").write_bytes(b"on disk")
    for kept in (root / "thumbnails").glob("*"):
        kept.unlink()
    release, held = threading.Event(), threading.Semaphore(0)

    def fetch(path: str, target: str) -> None:
        held.release()
        release.wait(120)  # longer than anything below waits, on however busy a machine
        raise FileNotFoundError(path)

    monkeypatch.setattr(bucket, "fetch_to", fetch)

    async def on_one_server() -> None:
        transport = httpx.ASGITransport(owner.app)
        cookies = dict(owner.cookies)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", cookies=cookies) as client:
            waiting = [asyncio.create_task(client.request(ask[0], ask[1], json=ask[2])) for _ in range(45)]
            try:
                async with asyncio.timeout(50):
                    while held._value < 8:
                        await asyncio.sleep(0.01)
                await asyncio.sleep(0.2)  # the others have come as far as they can
                async with asyncio.timeout(50):
                    here = await client.get("/projects/Shown/images/here.png")
                    classes = await client.get("/api/v1/projects/Shown/classes")
                assert (here.content, classes.json()) == (b"on disk", ["a"])
            finally:
                release.set()
                answers = await asyncio.gather(*waiting)
            tool = "tools" in ask[1]  # which says so in its content
            assert {answer.status_code for answer in answers} == {200 if tool else 404}
            assert not tool or all(answer.json()["isError"] for answer in answers)

    asyncio.run(on_one_server())


def test_a_thumbnail_is_made_of_a_picture_that_only_the_storage_has(browsers, bucket):
    owner, _ = browsers
    url = "/api/v1/projects/Shown/images/p.png/thumbnail"
    for kept in (project_root("Shown") / "thumbnails").glob("*"):
        kept.unlink()
    bucket.failure = FileNotFoundError("gone")
    assert owner.get(url).status_code == 404
    bucket.failure = ConnectionError("refused")
    assert owner.get(url).status_code == 503
    bucket.failure = None
    assert owner.get(url).headers["content-type"] == "image/webp" and bucket.on_the_event_loop == [False] * 3
    assert not bucket.path().exists(), "looking at a project does not fill the disk"


@pytest.mark.parametrize("name", [name for name in ASKS if name not in ("picture", "thumbnail")])
def test_work_on_a_picture_tells_a_missing_file_from_an_outage(browsers, bucket, name):
    owner, _ = browsers
    method, url, body = ASKS[name]
    bucket.failure = FileNotFoundError("gone")
    assert owner.request(method, url, json=body).status_code == 404
    bucket.failure = ConnectionError("refused")
    assert owner.request(method, url, json=body).status_code == 503


def test_a_picture_that_only_the_storage_has_is_drawn(browsers, bucket):
    owner, stranger = browsers
    assert stranger.get(f"{OF_IT}/render").status_code == 404 and bucket.asked == []
    assert owner.get(f"{OF_IT}/render").headers["content-type"] == "image/jpeg"
