"""The SDK v2 against a real server: typed answers that still read as 1.6 dicts,
lazy paging, retries, typed errors, streamed exports, resumable uploads,
batch writes, from_env, and the AsyncClient."""

from __future__ import annotations

import asyncio
import io
import socket
import threading
import time
import warnings
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.slow


def _png(path: Path, shade: int, size: tuple[int, int] = (40, 50)) -> Path:
    Image.fromarray(np.full((*size, 3), shade, np.uint8)).save(path)
    return path


@pytest.fixture(scope="module")
def server():
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Sdk", "Two", "sdktwo", "sdktwo@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("sdktwo").id)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "key": key}
    live.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def cars(server, tmp_path_factory):
    """A project of five images; p0..p2 carry a car prediction."""
    from visiofirm import Box, Client

    folder = tmp_path_factory.mktemp("cars")
    for i in range(5):
        _png(folder / f"p{i}.png", 40 * i)
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project("SdkCars", setup_type="Bounding Box", classes=["car", "bus"], files=[folder])
    for i in range(3):
        project.save_predictions(f"p{i}.png", [Box("car", 2, 3, 10, 12, confidence=0.9)])
    return project


# ------------------------------------------------------------------ typed answers
def test_answers_are_typed_and_still_read_as_1_6_dicts(cars):
    from visiofirm.schemas import AnnotationPage, ProjectDetail

    detail = cars.detail()
    assert isinstance(detail, ProjectDetail) and detail.classes == ["car", "bus"]
    page = cars.annotations("p0.png")
    assert isinstance(page, AnnotationPage)
    assert page.predictions[0].label == "car" and page.predictions[0].bbox == [2, 3, 10, 12]

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert page["predictions"][0]["label"] == "car"  # plain JSON underneath, as 1.6 gave
        assert {**detail}["name"] == "SdkCars"
        assert "classes" in detail and detail.get("nope", 7) == 7
        assert dict(detail.items())["setup_type"] == "Bounding Box"
        assert "name" in list(detail)
        assert len(page) == len(page.model_dump()) and page == page.model_dump(mode="json")
    assert caught and all(issubclass(w.category, DeprecationWarning) for w in caught)
    assert "AnnotationPage['predictions'] is deprecated" in str(caught[0].message)
    assert caught[0].filename == __file__  # points at the caller's line


def test_a_newer_servers_extra_fields_are_kept():
    from visiofirm.schemas import ImageCountsOut
    from visiofirm.sdk.models import one

    counts = one(
        ImageCountsOut, {"total": 1, "done": 1, "pre_annotated": 0, "unannotated": 0, "matching": 1, "new": 3}
    )
    assert counts.total == 1 and counts.model_extra == {"new": 3}


# ------------------------------------------------------------------------- paging
def test_images_are_paged_lazily(cars, monkeypatch):
    sizes: list[str] = []
    original = httpx.Client.send

    def spy(self, request, **kwargs):
        if request.url.path.endswith("/images/page"):
            sizes.append(request.url.params["limit"])
        return original(self, request, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", spy)
    images = cars.images(page_size=2)
    assert sizes == []  # nothing fetched yet
    assert [i.filename for i in images] == [f"p{i}.png" for i in range(5)]
    assert sizes == ["2", "2", "2"]
    sizes.clear()
    assert images.first().filename == "p0.png" and sizes == ["1"]
    assert [i.filename for i in images.list(3)] == ["p0.png", "p1.png", "p2.png"]
    assert len(images) == 5 and images[4].filename == "p4.png" and images[-1].filename == "p4.png"
    assert [i.filename for i in images[1:3]] == ["p1.png", "p2.png"]
    assert images.list(0) == [] and images[:0] == []
    with pytest.raises(IndexError):
        images[9]


def test_where_order_limit_offset_and_sample(cars):
    predicted = cars.images(where={"status": "pre_annotated"})
    assert len(predicted) == 3 and {i.filename for i in predicted} == {"p0.png", "p1.png", "p2.png"}
    assert [i.filename for i in cars.images(order="-name", limit=2)] == ["p4.png", "p3.png"]
    window = cars.images(offset=1, limit=2, page_size=1)
    assert [i.filename for i in window] == ["p1.png", "p2.png"] and len(window) == 2
    assert not cars.images(where={"has_class": "bus"})
    assert cars.image_counts(where={"has_class": "car"}).matching == 3
    drawn = cars.sample(2, seed=7)
    assert len(drawn) == 2 and drawn == cars.sample(2, seed=7)


def test_an_image_is_a_handle_too(cars):
    image = cars.images().first()
    assert image.annotations().predictions[0].confidence == pytest.approx(0.9)
    picture = image.render(max_side=64)
    assert picture.format == "JPEG" and max(picture.size) <= 64


def test_1_6_paging_and_export_still_work(cars):
    done, offset = [], 0
    while True:  # the 1.6 way: limit and offset over plain dicts
        page = cars.images(limit=2, offset=offset)
        if not page:
            break
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            done += [i["filename"] for i in page]
        offset += 2
    assert done == [f"p{i}.png" for i in range(5)]


def test_a_project_of_several_tasks(server, tmp_path):
    from visiofirm import Box, Client
    from visiofirm.errors import Conflict
    from visiofirm.schemas import TaskCreate

    vf = Client(server["url"], api_key=server["key"])
    assert {"box", "obb", "polygon", "classification"} <= {t.key for t in vf.annotation_types()}
    _png(tmp_path / "s0.png", 90)
    street = vf.create_project(
        "SdkStreet",
        setup_type="Multi-task",
        tasks=[TaskCreate(key="objects", type="box", classes=["car"])],
        files=[tmp_path],
    )
    street.tasks.add("weather", "classification", classes=["sunny", "rain"])
    assert [t.key for t in street.tasks.list()] == ["objects", "weather"]
    assert street.classes(task="weather") == ["sunny", "rain"]
    street.save_annotations("s0.png", [Box("car", 1, 2, 10, 10, task="objects")])
    street.save_annotations("s0.png", [{"label": "rain"}], task="weather")
    assert [a.label for a in street.annotations("s0.png", task="objects").annotations] == ["car"]
    assert {a.label for a in street.annotations("s0.png").annotations} == {"car", "rain"}
    assert street.tasks.update("weather", name="Sky").name == "Sky"
    with pytest.raises(Conflict):
        street.tasks.remove("weather")
    assert street.tasks.remove("weather", archive=True).archived
    with zipfile.ZipFile(io.BytesIO(street.export(tasks={"objects": "coco"}))) as archive:
        assert any(n.endswith(".json") for n in archive.namelist())


# ------------------------------------------------------------------------ errors
def test_refusals_are_typed_with_one_useful_line(server, cars):
    from visiofirm import Client
    from visiofirm.errors import NotFound, Stale, ValidationFailed

    vf = Client(server["url"], api_key=server["key"])
    with pytest.raises(NotFound) as missing:
        vf.project("Nope")
    assert missing.value.status_code == 404 and missing.value.code == "not_found"
    assert str(missing.value).startswith("Project not found")
    etag = cars.annotations("p3.png").etag
    cars.save_annotations("p3.png", [{"label": "car", "bbox": [1, 1, 4, 4]}], if_match=etag)
    with pytest.raises(Stale):
        cars.save_annotations("p3.png", [], if_match=etag)
    with pytest.raises(ValidationFailed) as bad:
        cars.save_batch(annotations={f"x{i}.png": [] for i in range(501)})
    assert bad.value.context["problems"]


def _client_with(handler, **options):
    from visiofirm import Client

    vf = Client("http://vf.test", api_key="k", backoff=0, **options)
    vf.close()
    vf._http = httpx.Client(base_url="http://vf.test", transport=httpx.MockTransport(handler))
    return vf


def test_errors_carry_the_request_id_and_incident():
    from visiofirm.errors import AdminRequired, VisioFirmError

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/admin/users"):
            body = {"error": "admin_required", "detail": "Admins only", "context": {"reason": "not_admin"}}
            return httpx.Response(403, json=body, headers={"X-Request-ID": "req-1"})
        body = {"error": "internal_error", "detail": "Unexpected", "incident": "inc-9", "request_id": "req-2"}
        return httpx.Response(500, json=body)

    vf = _client_with(handler)
    with pytest.raises(AdminRequired) as refused:
        vf.admin.users()
    assert refused.value.request_id == "req-1" and refused.value.context["reason"] == "not_admin"
    assert str(refused.value) == "Admins only [request req-1]"
    with pytest.raises(VisioFirmError) as broken:
        vf.me()
    assert (broken.value.request_id, broken.value.incident) == ("req-2", "inc-9")
    assert str(broken.value) == "Unexpected [request req-2, incident inc-9]"


def test_reads_are_retried_and_writes_only_when_never_sent():
    from visiofirm.errors import Unreachable

    calls: list[str] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) < 3:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"status": "ok", "version": "x"})

    assert _client_with(flaky).health().status == "ok" and calls == ["GET"] * 3

    for method in ("POST", "PUT", "DELETE"):  # it may have acted: never sent twice
        calls.clear()
        with pytest.raises(Unreachable):
            _client_with(flaky).request(method, "/projects", json={})
        assert calls == [method]

    def timing_out(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        raise httpx.ReadTimeout("slow", request=request)

    calls.clear()
    with pytest.raises(Unreachable):
        _client_with(timing_out).request("PUT", "/x", json={})
    assert calls == ["PUT"]

    def refused_once(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={})

    calls.clear()
    assert _client_with(refused_once).request("POST", "/x", json={}) == {} and calls == ["POST"] * 2

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        raise httpx.ConnectError("refused", request=request)

    calls.clear()
    with pytest.raises(Unreachable) as gone:
        _client_with(down, retries=2).health()
    assert calls == ["GET"] * 3 and "Cannot reach http://vf.test" in str(gone.value)


def test_retry_delay_grows_and_obeys_retry_after():
    from visiofirm.sdk._http import Retry

    policy = Retry(attempts=3, backoff=1.0)
    assert 0.5 <= policy.delay(0, None) <= 1.5 and 1.0 <= policy.delay(1, None) <= 3.0
    assert policy.delay(2, httpx.Response(503, headers={"Retry-After": "7"})) == 7.0


# ------------------------------------------------------------- files and batches
def test_export_streams_to_disk(cars, tmp_path):
    cars.accept_predictions(min_confidence=0.1)
    seen: list[tuple[int, int]] = []
    archive = cars.export(
        "coco", to=tmp_path / "cars.zip", progress=lambda done, total: seen.append((done, total))
    )
    assert archive == tmp_path / "cars.zip" and zipfile.ZipFile(archive).namelist()
    assert not (tmp_path / "cars.zip.part").exists() and seen[-1][0] == archive.stat().st_size
    assert zipfile.ZipFile(io.BytesIO(cars.export(format="YOLO"))).namelist()  # 1.6: bytes in memory
    images = cars.download_images(tmp_path / "originals.zip", images=["p1.png", "p2.png"])
    assert sorted(Path(n).name for n in zipfile.ZipFile(images).namelist()) == ["p1.png", "p2.png"]


def test_an_upload_resumes_where_it_stopped(server, tmp_path, monkeypatch):
    from visiofirm import Client
    from visiofirm.sdk import _shared

    monkeypatch.setattr(_shared, "UPLOAD_CHUNK_BYTES", 4096)
    vf = Client(server["url"], api_key=server["key"])
    small = _png(tmp_path / "small.png", 9, size=(8, 8))
    large = tmp_path / "large.png"
    Image.fromarray(np.random.default_rng(1).integers(0, 255, (80, 80, 3), np.uint8)).save(large)
    assert large.stat().st_size > 3 * 4096

    first = vf.upload([small])
    # An earlier run sent the large file's first two chunks, then stopped.
    data = large.read_bytes()
    for index in range(2):
        vf.request(
            "PUT",
            f"/uploads/{first.upload_id}/chunks",
            data={"file_id": _shared.file_id(large), "chunk_index": index},
            files=[("chunk", ("large.png", data[index * 4096 : (index + 1) * 4096]))],
        )
    assert vf.upload_status(first.upload_id).pending_chunks == {_shared.file_id(large): 2}

    sent: list[int] = []
    resumed = vf.upload(
        [small, large], upload_id=first.upload_id, progress=lambda done, total: sent.append(done)
    )
    assert resumed.upload_id == first.upload_id and resumed.stored == 2
    assert vf.upload_status(first.upload_id).files == {
        "small.png": small.stat().st_size,
        "large.png": len(data),
    }
    assert sent[0] == small.stat().st_size + 4096  # skipped the stored file and the chunk kept
    project = vf.create_project("SdkResumed", setup_type="Bounding Box", classes=["car"])
    assert project.import_upload(first.upload_id).new_images == 2


def test_a_failed_upload_says_how_to_resume(tmp_path):
    from visiofirm.errors import StorageFull

    def full(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/uploads":
            return httpx.Response(201, json={"upload_id": "u1"})
        return httpx.Response(507, json={"error": "insufficient_storage", "detail": "Disk full"})

    with pytest.raises(StorageFull) as refused:
        _client_with(full).upload([_png(tmp_path / "a.png", 1)])
    assert refused.value.context["upload_id"] == "u1"


def test_batch_writes_go_many_images_per_request(cars, monkeypatch):
    from visiofirm import Box, Polygon
    from visiofirm.errors import NotFound, ValidationFailed

    posts: list[int] = []
    original = httpx.Client.send

    def spy(self, request, **kwargs):
        if request.url.path.endswith("/annotations/batch"):
            posts.append(len(request.content))
        return original(self, request, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", spy)
    with cars.batch(size=2) as batch:
        for i in range(5):
            batch.predict(f"p{i}.png", Box("bus", 1, 1, 5, 5, confidence=0.4), Box("car", 9, 9, 5, 5))
        batch.annotate("p4.png", Polygon("car", [(1, 1), (9, 1), (9, 9)]))
    assert len(posts) == 3  # two full requests, then the rest on leaving the block
    assert (batch.saved.images, batch.saved.predictions, batch.saved.annotations) == (5, 10, 1)
    final = cars.annotations("p4.png")
    assert [a.type for a in final.annotations] == ["polygon"] and len(final.predictions) == 2

    with pytest.raises(ValidationFailed), cars.batch(size=1) as batch:
        batch.predict("p0.png", Box("car", 0, 0, 3, 3))  # sent at once: size 1
        batch.predict("p0.png", Box("car", 5, 5, 3, 3))  # would replace the first
    assert len(cars.annotations("p0.png").predictions) == 1
    cars.save_batch(
        predictions={f"p{i}.png": [Box("car", 9, 9, 5, 5), Box("bus", 1, 1, 5, 5)] for i in range(5)}
    )

    with pytest.raises(NotFound):  # every image is checked before anything is written
        cars.save_batch(predictions={"p0.png": [Box("car", 0, 0, 3, 3)], "missing.png": []})
    assert len(cars.annotations("p0.png").predictions) == 2

    with pytest.raises(RuntimeError), cars.batch() as batch:
        batch.predict("p0.png", Box("car", 0, 0, 3, 3))
        raise RuntimeError("stop")
    assert len(cars.annotations("p0.png").predictions) == 2  # nothing sent after the error


def test_a_write_can_be_a_draft_or_refused_when_stale(cars):
    from visiofirm import Box
    from visiofirm.errors import Stale, VisioFirmError

    cars.save_predictions("p3.png", [Box("bus", 1, 1, 5, 5)])
    seen = cars.annotations("p3.png")
    cars.save_batch(
        annotations={"p3.png": [Box("car", 1, 1, 5, 5), Box("bus", 1, 1, 5, 5, confidence=0.5)]},
        draft=True,
        if_match={"p3.png": seen.etag},
    )
    drafted = cars.annotations("p3.png")
    assert len(drafted.annotations) == len(drafted.predictions) == 1  # a finished save drops predictions
    one = drafted.annotations[0].id
    for stale in (
        lambda: cars.save_batch(annotations={"p3.png": []}, if_match={"p3.png": seen.etag}),
        lambda: cars.update_annotation(one, label="bus", if_match=seen.etag),
        lambda: cars.delete_annotation(one, if_match=seen.etag),
    ):
        with pytest.raises(Stale):
            stale()
    assert cars.annotations("p3.png").etag == drafted.etag
    with pytest.raises(VisioFirmError):  # branches need a plugin, here as for one image
        cars.save_batch(annotations={"p3.png": []}, ref="experiment")
    cars.delete_annotation(one, if_match=drafted.etag)
    assert cars.annotations("p3.png").annotations == []


def test_video_frames_still_answer_their_1_6_string_keys():
    from visiofirm.schemas import FrameAnnotations
    from visiofirm.sdk import Frames

    frames = Frames({3: FrameAnnotations()})
    with pytest.warns(DeprecationWarning):
        assert frames["3"] is frames[3] is frames.get("3") and "3" in frames


# --------------------------------------------------------------------- from_env
def test_from_env_reads_the_environment_then_the_cli_login(server, tmp_path, monkeypatch):
    from visiofirm import AsyncClient, Client
    from visiofirm.sdk.config import Credentials, ServerLogin

    for name in ("VISIOFIRM_URL", "VISIOFIRM_API_KEY", "VISIOFIRM_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    Credentials(default=server["url"], servers={server["url"]: ServerLogin(token=server["key"])}).save()
    assert Client.from_env().me().username == "sdktwo"

    monkeypatch.setenv("VISIOFIRM_URL", server["url"].removeprefix("http://"))
    monkeypatch.setenv("VISIOFIRM_API_KEY", "wrong")
    vf = AsyncClient.from_env()
    assert vf.base_url == server["url"]
    assert asyncio.run(vf.aclose()) is None


# ------------------------------------------------------------------------- async
def test_the_async_client(server, cars, tmp_path):
    from visiofirm import AsyncClient, Box
    from visiofirm.errors import NotFound

    async def pipeline() -> tuple[list[str], int, Path]:
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            with pytest.raises(NotFound):
                await vf.project("Nope")
            project = await vf.project(cars.name)
            names = [image.filename async for image in project.images(page_size=2)]
            first = await project.images(where={"status": "done"}).first()
            assert first is not None
            await asyncio.gather(
                *(project.save_predictions(n, [Box("bus", 3, 3, 6, 6, confidence=0.6)]) for n in names)
            )
            saved = (await project.annotations("p1.png")).predictions
            archive = await project.export("yolo", to=tmp_path / "async.zip")
            return names, len(saved), archive

    names, predictions, archive = asyncio.run(pipeline())
    assert names == [f"p{i}.png" for i in range(5)] and predictions == 1
    assert zipfile.ZipFile(archive).namelist()


def test_async_upload_and_job_wait(server, tmp_path):
    from visiofirm import AsyncClient
    from visiofirm.errors import VisioFirmError

    _png(tmp_path / "a.png", 10)

    async def upload() -> int:
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            project = await vf.create_project(
                "SdkAsync", setup_type="Classification", classes=["dark"], files=[tmp_path]
            )
            return await project.images().count()

    assert asyncio.run(upload()) == 1

    states = iter(["running", "running", "completed", "running", "failed"])

    def jobs(request: httpx.Request) -> httpx.Response:
        state = next(states)
        return httpx.Response(
            200, json={"id": "j1", "kind": "t", "state": state, "progress": 50, "detail": "boom"}
        )

    async def wait() -> str:
        vf = AsyncClient("http://vf.test")
        await vf.aclose()
        vf._http = httpx.AsyncClient(base_url="http://vf.test", transport=httpx.MockTransport(jobs))
        async with vf:
            done = await vf.job("j1").wait(poll=0)
            with pytest.raises(VisioFirmError, match="boom"):
                await vf.job("j1").wait(poll=0)
            return done.state

    assert asyncio.run(wait()) == "completed"


def test_async_file_work_stays_off_the_event_loop(tmp_path, monkeypatch):
    """Reading uploads, hashing, and writing a download all happen on other threads."""
    from visiofirm import AsyncClient
    from visiofirm.sdk import _shared
    from visiofirm.sdk.aio import AsyncProject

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
            return httpx.Response(200, content=b"z" * 3_000_000)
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
    assert archive.stat().st_size == 3_000_000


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
    body = {"content": b"zip"} if ending == "unwritable" else {"stream": _Cut(3)}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, **body))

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
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=_Cut(10_000)))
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


def test_moved_names_still_import_from_where_they_were():
    from visiofirm.sdk import aio, aio_records, models, records

    for name in ("Image", "ImagePage", "Incident", "Queue", "Run", "Track"):
        assert getattr(models, name) is getattr(records, name)
    for name in ("AsyncRun", "AsyncTrack"):
        assert getattr(models, name) is getattr(aio_records, name)
    assert (aio.Image, aio.ImagePage) == (aio_records.AsyncImage, aio_records.AsyncImagePage)
    with pytest.raises(ImportError):
        from visiofirm.sdk.models import NoSuchName  # noqa: F401


def test_a_cancelled_download_is_closed_and_raises_the_cancellation(tmp_path):
    from visiofirm import AsyncClient
    from visiofirm.sdk.aio import AsyncProject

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
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Endless()))
        vf._http = httpx.AsyncClient(base_url="http://vf.test", transport=transport)
        async with vf:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(AsyncProject(vf, "Cars").export("coco", to=tmp_path / "a.zip"), 0.2)

    asyncio.run(run())
    assert closed and list(tmp_path.iterdir()) == []


# ------------------------------------------------------- attributes and keypoints
def test_class_schema_keypoints_attributes_and_filters(server, tmp_path):
    from visiofirm import Client, Keypoints, Point, Polyline
    from visiofirm.schemas import TaskCreate

    _png(tmp_path / "sdkpose.png", 120)
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project(
        "SdkPose",
        setup_type="Multi-task",
        tasks=[TaskCreate(key="pose", type="keypoints", classes=["person"])],
        files=[tmp_path],
    )
    project.tasks.add("lines", "polyline", classes=["route"])
    project.tasks.add("dots", "point", classes=["dot"])
    attributes = [
        {"key": "occluded", "type": "bool", "hotkey": "1"},
        {"key": "activity", "type": "select", "options": ["Standing", "Walking"]},
    ]
    schema = project.class_schema("person", attributes=attributes, skeleton="coco17", task="pose")
    assert [a.key for a in schema.attributes] == ["occluded", "activity"]
    assert schema.skeleton is not None and schema.skeleton.name == "COCO person"
    assert len(project.class_schema("person", task="pose").skeleton.points) == 17
    cleared = project.class_schema("person", skeleton=None, task="pose")
    assert cleared.skeleton is None and len(cleared.attributes) == 2
    assert project.class_schema("person", skeleton="coco17", task="pose").skeleton is not None
    # The task travels as a query parameter: a class on a later task resolves there.
    lines_schema = project.class_schema("route", [{"key": "lanes", "type": "number"}], task="lines")
    assert lines_schema.name == "route" and lines_schema.attributes[0].key == "lanes"

    points = [[10.0 + i, 20.0 + i, 2] for i in range(17)]
    project.save_predictions(
        "sdkpose.png",
        [
            Keypoints("person", points, attributes={"occluded": True, "activity": "Standing"}, task="pose"),
            Polyline("route", [(1, 2), (9, 8)], task="lines"),
            Point("dot", 40, 18, task="dots"),
        ],
    )
    page = project.annotations("sdkpose.png")
    by_type = {item.type: item for item in page.predictions}
    assert by_type["keypoints"].keypoints[0] == [10.0, 20.0, 2.0]
    assert by_type["keypoints"].attributes["activity"] == "Standing"
    assert by_type["polyline"].geometry == {"points": [[1.0, 2.0], [9.0, 8.0]]}
    assert by_type["point"].geometry == {"x": 40.0, "y": 18.0}
    assert project.image_counts(where={"attr.occluded": "true"}).matching == 1
    assert project.image_counts(where={"attr.activity": "Walking"}).matching == 0


def test_async_class_schema_and_keypoints(server, tmp_path):
    from visiofirm import AsyncClient, Keypoints
    from visiofirm.schemas import TaskCreate

    _png(tmp_path / "asyncpose.png", 130)

    async def run():
        async with AsyncClient(server["url"], api_key=server["key"]) as vf:
            project = await vf.create_project(
                "AsyncPose",
                setup_type="Multi-task",
                tasks=[
                    TaskCreate(key="pose", type="keypoints", classes=["person"]),
                    TaskCreate(key="lines", type="polyline", classes=["route"]),
                ],
                files=[tmp_path],
            )
            schema = await project.class_schema(
                "person",
                attributes=[{"key": "note", "type": "text"}],
                skeleton="coco17",
                task="pose",
            )
            assert schema.skeleton is not None and len(schema.attributes) == 1
            got = await project.class_schema("person", task="pose")
            assert got.skeleton.name == "COCO person"
            route = await project.class_schema("route", [{"key": "lanes", "type": "number"}], task="lines")
            assert route.name == "route" and route.attributes[0].key == "lanes"
            await project.save_predictions(
                "asyncpose.png",
                [Keypoints("person", [[i, i, 2] for i in range(17)], attributes={"note": "hi"}, task="pose")],
            )
            page = await project.annotations("asyncpose.png")
            assert page.predictions[0].attributes == {"note": "hi"}
            assert len(page.predictions[0].keypoints) == 17

    asyncio.run(run())
