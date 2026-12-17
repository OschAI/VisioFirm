"""The OCR SDK against a real server: project.ocr().wait(), image.text(), TextRegion,
read_text, search_text and set_reading_order (sync and async)."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from visiofirm.inference.ocr import OcrEngine, TextBox

pytestmark = pytest.mark.slow


class _FakeOcr(OcrEngine):
    name = "rapidocr"

    def _read(self, image: Image.Image, *, languages, granularity):
        width, height = image.size
        w, h = max(1.0, width - 4.0), max(1.0, min(height - 4.0, height / 2))
        return [
            TextBox("60606", 0.93, (2.0, 2.0, w, h), (2.0, 2.0, 2.0 + w, 2.0, 2.0 + w, 2.0 + h, 2.0, 2.0 + h))
        ]


@pytest.fixture(scope="module")
def server():
    import uvicorn

    import visiofirm
    import visiofirm.services.ocr as ocr_service
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Sdk", "Ocr", "sdkocr", "sdkocr@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("sdkocr").id)
    fake = _FakeOcr()
    original = ocr_service.load_engine
    ocr_service.load_engine = lambda name="auto": fake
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
    ocr_service.load_engine = original


def _png(path: Path, shade: int = 128) -> Path:
    Image.fromarray(np.full((48, 64, 3), shade, np.uint8)).save(path)
    return path


def test_the_sdk_reads_searches_and_orders_text(server, tmp_path):
    from visiofirm import Client, TextRegion

    folder = tmp_path / "imgs"
    folder.mkdir()
    _png(folder / "p0.png", 80)
    _png(folder / "p1.png", 160)
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project(
        "SdkOcr", setup_type="Text Recognition (OCR)", classes=["text"], ocr_language="en", files=[folder]
    )
    assert project.tasks.list()[0].config["language"] == "en"
    job = project.ocr(engine="rapidocr", languages=["en"], granularity="line").wait()
    assert job.state == "completed"
    assert job.result["predictions"] == 2

    image = next(iter(project.images()))
    assert image.text() == "60606"
    result = project.read_text("p0.png", region=[2, 2, 40, 20])
    assert result.engine == "rapidocr" and result.text == "60606"
    found = project.search_text("60606")
    assert found.total == 2 and {m.image for m in found.matches} == {"p0.png", "p1.png"}

    # Accept as annotations with TextRegion models and explicit reading order.
    saved = project.save_annotations(
        "p0.png",
        [
            TextRegion("60606", x=2, y=2, width=60, height=24, reading_order=2),
            TextRegion("Main St", x=2, y=28, width=60, height=16, reading_order=1, label="text"),
        ],
    )
    assert saved.saved == 2
    page = project.annotations("p0.png")
    ids = {a.text: a.id for a in page.annotations}
    ordered = project.set_reading_order("p0.png", [ids["60606"], ids["Main St"]])
    assert ordered.order == [ids["60606"], ids["Main St"]] and ordered.updated == 2
    after = {a.text: a for a in project.annotations("p0.png").annotations}
    assert after["60606"].reading_order == 1 and after["Main St"].reading_order == 2

    async def check_async() -> None:
        from visiofirm import AsyncClient

        async with AsyncClient(server["url"], api_key=server["key"]) as client:
            project_async = await client.project("SdkOcr")
            found_async = await project_async.search_text("Main")
            assert found_async.total == 1 and found_async.matches[0].text == "Main St"
            read = await project_async.read_text("p1.png", languages=["fr"])
            assert read.text == "60606"
            job_async = await project_async.ocr(images=["p1.png"])
            done = await job_async.wait()
            assert done.state == "completed"

    asyncio.run(check_async())
