"""A picture is what a person sees: upright, whatever its file's EXIF orientation, from the upload to the export."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path

import numpy as np
import platform_fixtures
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.cached_models import SAM2, needs_model
from tests.turned_pictures import (
    BLOCK,
    BLOCK_PARTS,
    HEIGHT,
    ORIENTATION,
    SIDEWAYS,
    STORED,
    WIDTH,
    block_in,
    turned,
)
from visiofirm.accounts.access import project_root
from visiofirm.core.pictures import read_rgb, size_of
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.click_segment import ClickSegmenter
from visiofirm.services.imports.pictures import measure

client = platform_fixtures.client
KINDS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "AVIF": "avif"}
EVERY = [(orientation, "JPEG") for orientation in STORED] + [(6, "PNG"), (3, "PNG"), (6, "AVIF"), (2, "AVIF")]
CLOSE = 0.04


def _project(client: TestClient, kind: str, files: dict[str, bytes]) -> str:
    body = {"name": f"Turned{uuid.uuid4().hex[:6]}", "setup_type": kind, "classes": ["block"]}
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    sent = client.post(f"/projects/{name}/images", files=[("files", one) for one in files.items()])
    assert sent.json()["added"] == len(files), sent.text
    return name


def _export(client: TestClient, name: str, fmt: str) -> dict[str, bytes]:
    answer = client.post(f"/projects/{name}/exports", json={"format": fmt})
    assert answer.status_code == 200, answer.text
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        return {member: archive.read(member) for member in archive.namelist()}


def _imported(client: TestClient, kind: str, files: dict[str, bytes]) -> tuple[str, list[dict]]:
    """A new project of these files, pictures and labels alike; and what was refused."""
    upload = client.post("/uploads").json()["upload_id"]
    sent = client.post(f"/uploads/{upload}/batch", files=[("files", one) for one in files.items()])
    assert sent.status_code == 200, sent.text
    body = {"name": f"Back{uuid.uuid4().hex[:6]}", "setup_type": kind, "classes": ["block"]}
    made = client.post("/projects", json={**body, "upload_id": upload})
    assert made.status_code == 201, made.text
    return made.json()["name"], made.json()["rejected"]


def _boxes(client: TestClient, name: str, image: str) -> list[list[float]]:
    held = client.get(f"/projects/{name}/images/{image}/annotations").json()["annotations"]
    return [one["bbox"] for one in held]


def _only(files: dict[str, bytes], suffix: str, inside: str = "") -> bytes:
    (found,) = [data for name, data in files.items() if name.endswith(suffix) and inside in name]
    return found


@pytest.mark.parametrize(("orientation", "kind"), EVERY)
def test_a_picture_is_upright_from_the_upload_to_the_export_and_back(
    client: TestClient, orientation: int, kind: str
) -> None:
    file, data = f"a.{KINDS[kind]}", turned(orientation, kind)
    name = _project(client, "Bounding Box", {file: data})
    record = ProjectRepository.open(project_root(name)).images.named(file)
    assert record.size == (WIDTH, HEIGHT)

    small = Image.open(io.BytesIO(client.get(f"/projects/{name}/images/{file}/thumbnail").content))
    drawn = Image.open(io.BytesIO(client.get(f"/projects/{name}/images/{file}/render?overlay=none").content))
    for picture in (small, drawn, read_rgb(record.path)):  # the last is what every model gets
        assert picture.size == (WIDTH, HEIGHT)
        assert block_in(picture) == pytest.approx(BLOCK_PARTS, abs=CLOSE)

    item = {"annotations": [{"label": "block", "bbox": list(BLOCK)}]}
    assert client.put(f"/projects/{name}/images/{file}/annotations", json=item).status_code == 200
    yolo, coco = _export(client, name, "YOLO"), _export(client, name, "COCO")
    assert _only(yolo, file) == _only(coco, file) == data  # byte for byte
    x, y, width, height = BLOCK_PARTS
    row = [float(cell) for cell in _only(yolo, "a.txt").split()[1:]]
    assert row == pytest.approx([x + width / 2, y + height / 2, width, height], abs=1e-4)
    document = json.loads(_only(coco, ".json"))
    assert [document["images"][0][key] for key in ("width", "height")] == [WIDTH, HEIGHT]
    assert document["annotations"][0]["bbox"] == list(BLOCK)

    labels = {"a.txt": _only(yolo, "a.txt"), "data.yaml": _only(yolo, "data.yaml")}
    for files in (labels, {"coco.json": _only(coco, ".json")}):
        again, rejected = _imported(client, "Bounding Box", {file: data, **files})
        assert rejected == []
        assert _boxes(client, again, file) == [pytest.approx(BLOCK, abs=0.01)]


@pytest.mark.parametrize("orientation", STORED)
def test_a_mask_lies_on_the_picture_as_it_is_seen(client: TestClient, orientation: int) -> None:
    name = _project(client, "Semantic Segmentation", {"a.jpg": turned(orientation)})
    labels = np.zeros((HEIGHT, WIDTH), dtype=np.uint8)
    x, y, width, height = BLOCK
    labels[y : y + height, x : x + width] = 1
    sent = io.BytesIO()
    Image.fromarray(labels).save(sent, "PNG")
    put = client.put(f"/projects/{name}/images/a.jpg/mask", files={"file": ("m.png", sent.getvalue())})
    assert put.status_code == 200, put.text
    files = _export(client, name, "MASK")
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(_only(files, "a.png")))), labels)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for member, data in files.items():
            archive.writestr(member, data)
    back, rejected = _imported(client, "Semantic Segmentation", {"own.zip": packed.getvalue()})
    assert rejected == [] and _boxes(client, back, "a.jpg") == [list(BLOCK)]


def test_the_texts_cut_out_for_paddleocr_are_upright(client: TestClient) -> None:
    name = _project(client, "Text Recognition (OCR)", {"a.jpg": turned(6)})
    item = {"annotations": [{"label": "block", "bbox": list(BLOCK), "text": "red"}]}
    saved = client.put(f"/projects/{name}/images/a.jpg/annotations", json=item)
    assert saved.status_code == 200, saved.text
    crop = Image.open(io.BytesIO(_only(_export(client, name, "PADDLEOCR"), "_1.jpg")))
    assert crop.size == BLOCK[2:] and block_in(crop) == pytest.approx((0, 0, 1, 1), abs=CLOSE)


@needs_model(SAM2)
@pytest.mark.parametrize("orientation", STORED)
def test_one_click_finds_what_is_seen_there(tmp_path: Path, orientation: int) -> None:
    path = tmp_path / "a.jpg"
    path.write_bytes(turned(orientation))
    x, y, width, height = BLOCK
    segmenter = ClickSegmenter()
    try:
        found = segmenter.click(str(path), "a", [(x + width / 2, y + height / 2)], [1], whole_object=True)
    finally:
        segmenter.shutdown()
    assert found.mask.shape == (HEIGHT, WIDTH)
    rows, columns = np.nonzero(found.mask)
    around = (columns.min(), rows.min(), columns.max() + 1, rows.max() + 1)
    assert around == pytest.approx((x, y, x + width, y + height), abs=3)


# ------------------------------------------------------------------ what a file may say
BROKEN = {
    "nothing": b"",
    "cut off": b"Exif\0\0MM\0*\0\0",
    "no TIFF": b"Exif\0\0what is this",
    "no such turn": (lambda said: (said.__setitem__(ORIENTATION, 9), said.tobytes())[1])(Image.Exif()),
}


@pytest.mark.parametrize("said", BROKEN)
@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_picture_whose_exif_is_broken_stays_as_it_is_stored(tmp_path: Path, said: str, kind: str) -> None:
    path = tmp_path / f"a.{KINDS[kind]}"
    path.write_bytes(turned(1, kind, exif=BROKEN[said]))
    assert size_of(path) == read_rgb(path).size == (WIDTH, HEIGHT)
    assert [entry[1:] for entry in measure([path]).images] == [(WIDTH, HEIGHT)]


def test_a_webp_stays_as_it_is_stored_as_browsers_show_it(tmp_path: Path) -> None:
    """Chrome and Firefox do not turn one; the browser suite ``turned`` says when that changes."""
    path = tmp_path / "a.webp"
    path.write_bytes(turned(6, "WEBP"))
    assert size_of(path) == read_rgb(path).size == (HEIGHT, WIDTH)


# ------------------------------------------------------------------ files that count from the stored pixels
LYING = {"width": HEIGHT, "height": WIDTH}


def _coco(stated: dict[str, int]) -> bytes:
    return json.dumps(
        {
            "images": [{"id": 1, "file_name": "a.jpg", **stated}],
            "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [24, 16, 24, 32]}],
            "categories": [{"id": 1, "name": "block"}],
        }
    ).encode()


def _cvat(width: int, height: int) -> bytes:
    box = '<box label="block" xtl="24" ytl="16" xbr="48" ybr="48"/>'
    image = f'<image id="0" name="a.jpg" width="{width}" height="{height}">{box}</image>'
    return f"<annotations><version>1.1</version>{image}</annotations>".encode()


def _labelme(width: int, height: int) -> bytes:
    shape = {"label": "block", "shape_type": "rectangle", "points": [[24, 16], [48, 48]]}
    said = {"version": "5", "imagePath": "a.jpg", "imageWidth": width, "imageHeight": height}
    return json.dumps({**said, "shapes": [shape]}).encode()


def _labelstudio(width: int, height: int) -> bytes:
    value = {"x": 18.75, "y": 20, "width": 18.75, "height": 40, "rotation": 0, "rectanglelabels": ["block"]}
    region = {"type": "rectanglelabels", "original_width": width, "original_height": height, "value": value}
    return json.dumps([{"data": {"image": "a.jpg"}, "annotations": [{"result": [region]}]}]).encode()


FILES = {
    "coco.json": _coco(LYING),
    "cvat.xml": _cvat(HEIGHT, WIDTH),
    "a.json": _labelme(HEIGHT, WIDTH),
    "tasks.json": _labelstudio(HEIGHT, WIDTH),
}


@pytest.mark.parametrize("orientation", [*SIDEWAYS, 1])
@pytest.mark.parametrize("file", FILES)
def test_labels_for_the_picture_on_its_side_are_refused_in_words(
    client: TestClient, file: str, orientation: int
) -> None:
    """One without orientation takes them as ever: such a file can have its width and height mixed up."""
    name, rejected = _imported(client, "Bounding Box", {"a.jpg": turned(orientation), file: FILES[file]})
    if orientation == 1:
        assert rejected == [] and len(_boxes(client, name, "a.jpg")) == 1
        return
    assert _boxes(client, name, "a.jpg") == []
    assert {told["filename"] for told in rejected} == {file}
    assert "on its side" in rejected[-1]["reason"] and "a.jpg" in rejected[-1]["reason"], rejected


@pytest.mark.parametrize("fmt", ["COCO_TEXT", "PAGE_XML"])
def test_texts_for_the_picture_on_its_side_are_refused_in_words(client: TestClient, fmt: str) -> None:
    name = _project(client, "Text Recognition (OCR)", {"a.jpg": turned(6)})
    item = {"annotations": [{"label": "block", "bbox": list(BLOCK), "text": "red"}]}
    assert client.put(f"/projects/{name}/images/a.jpg/annotations", json=item).status_code == 200
    ((file, data),) = [
        (member, data)
        for member, data in _export(client, name, fmt).items()
        if member.endswith((".json", ".xml")) and b"a.jpg" in data
    ]
    text = data.decode()
    for upright, lying in (
        (f'"width": {WIDTH}', f'"width": {HEIGHT}'),
        (f'"height": {HEIGHT}', f'"height": {WIDTH}'),
        (f'imageWidth="{WIDTH}"', f'imageWidth="{HEIGHT}"'),
        (f'imageHeight="{HEIGHT}"', f'imageHeight="{WIDTH}"'),
    ):
        text = text.replace(upright, lying)
    assert text != data.decode()
    sent = {"a.jpg": turned(6), Path(file).name: text.encode()}
    back, rejected = _imported(client, "Text Recognition (OCR)", sent)
    assert _boxes(client, back, "a.jpg") == []
    assert "on its side" in rejected[-1]["reason"], rejected
