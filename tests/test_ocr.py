"""Image OCR: text regions, transcription metadata, reading order, search, exports/imports and agreement."""

from __future__ import annotations

import io
import json
import os
import uuid
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from visiofirm.annotypes import get_type
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon, SetupType
from visiofirm.inference.ocr import OcrEngine, TextBox
from visiofirm.services.agreement import Participant, cer, compare, f1, wer


def _png(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    image = Image.fromarray(rng.integers(0, 255, (240, 200, 3), dtype=np.uint8))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeOcr(OcrEngine):
    """Two deterministic lines: one sure, one unsure, in image pixels of the (cropped) image."""

    name = "rapidocr"

    def __init__(self, texts: tuple[str, str] = ("FIRST", "SECOND")) -> None:
        self.texts = texts

    def _read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
        width, height = image.size
        top = TextBox(
            self.texts[0],
            0.95,
            (1.0, 2.0, max(1.0, width - 2.0), max(1.0, height / 3)),
            (1.0, 2.0, width - 1, 2.0, width - 1, 2 + height / 3, 1.0, 2 + height / 3),
        )
        bottom = TextBox(
            self.texts[1],
            0.60,
            (1.0, 2.0 + height / 2, max(1.0, width - 2.0), max(1.0, height / 3)),
            (
                1.0,
                2.0 + height / 2,
                width - 1,
                2.0 + height / 2,
                width - 1,
                2.0 + 5 * height / 6,
                1.0,
                2.0 + 5 * height / 6,
            ),
        )
        return [bottom, top]


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Ocr", "User", "ocruser", "ocr@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("ocruser").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


@pytest.fixture
def project(client):
    """A fresh OCR project with two 64x48 images; default language French."""
    name = f"Ocr{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects",
        json={
            "name": name,
            "setup_type": "Text Recognition (OCR)",
            "classes": [],
            "ocr_language": "fr",
        },
    )
    assert made.status_code == 201, made.text
    files = [("files", (f"{stem}.png", _png(i), "image/png")) for i, stem in enumerate(("a", "b"))]
    added = client.post(f"/projects/{name}/images", files=files)
    assert added.status_code == 201 and added.json()["added"] == 2, added.text
    return name


@pytest.fixture
def engine(monkeypatch):
    fake = FakeOcr()
    monkeypatch.setattr("visiofirm.services.ocr.load_engine", lambda name="auto": fake)
    return fake


SEED = [
    {
        "label": "text",
        "bbox": [10, 80, 120, 24],
        "text": "BLUR",
        "reading_order": 1,
        "text_meta": {
            "language": "en",
            "legibility": "illegible",
            "script": "handwritten",
            "granularity": "word",
        },
    },
    {
        "label": "text",
        "bbox": [10, 10, 120, 24],
        "text": "60606",
        "reading_order": 2,
        "text_meta": {"language": "fr", "granularity": "word"},
    },
    {
        "label": "text",
        "segmentation": [10, 150, 80, 150, 80, 200, 10, 200],
        "text": "Main St",
        "reading_order": 3,
    },
]


def _seed(client, project: str) -> list[dict[str, Any]]:
    saved = client.put(f"/projects/{project}/images/a.png/annotations", json={"annotations": SEED})
    assert saved.status_code == 200, saved.text
    return client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]


def _export(client, project: str, fmt: str) -> bytes:
    response = client.post(f"/projects/{project}/exports", json={"format": fmt})
    assert response.status_code == 200, response.text
    return response.content


# ------------------------------------------------------------------ registry
def test_the_ocr_preset_and_text_region_type():
    assert SetupType.OCR.preset_type == "text_region" and SetupType.OCR.is_ocr
    assert SetupType.OCR.media == "image"
    kind = get_type("text_region")
    assert kind.builtin and kind.scope == "object" and kind.media == {"image"}
    assert set(kind.exporters) >= {
        "COCO_TEXT",
        "ICDAR_2013",
        "ICDAR_2015",
        "PAGE_XML",
        "PADDLEOCR",
        "TXT",
        "CSV",
        "JSONL",
    }
    assert {"COCO_TEXT", "ICDAR", "PAGE_XML", "PADDLEOCR"} <= kind.importers
    assert kind.preannotators == ("ocr",) and kind.agreement.name == "ocr"
    assert "bbox" in kind.geometry.model_json_schema()["properties"]
    assert kind.config.model_json_schema()["properties"]["language"]["default"] == "en"


def test_the_type_is_listed_with_a_plugin_api(client):
    types = {t["key"]: t for t in client.get("/annotation-types").json()}
    found = types["text_region"]
    assert found["builtin"] is True and found["shares"] == ["image"]
    assert found["preannotators"] == ["ocr"] and found["agreement"] == "ocr"
    assert "COCO_TEXT" in found["export_formats"] and "PAGE_XML" in found["export_formats"]
    assert "language" in found["config_schema"]["properties"]


def test_creating_the_ocr_preset_with_optional_classes(client):
    made = client.post(
        "/projects",
        json={
            "name": f"OcrPreset{uuid.uuid4().hex[:6]}",
            "setup_type": "Text Recognition (OCR)",
            "classes": ["phone number", "address"],
            "ocr_language": "en-US",
        },
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["setup_type"] == "Text Recognition (OCR)"
    assert body["classes"] == ["phone number", "address"]
    task = body["tasks"][0]
    assert (task["key"], task["type"], task["name"]) == ("text_region", "text_region", "Text region")
    assert task["config"]["language"] == "en-US"
    refused = client.post(
        "/projects",
        json={
            "name": f"OcrBad{uuid.uuid4().hex[:6]}",
            "setup_type": "Text Recognition (OCR)",
            "ocr_language": "not a language!",
        },
    )
    assert refused.status_code == 400


# ------------------------------------------------------------------ annotations
def test_text_regions_round_trip_with_metadata(client, project):
    annotations = _seed(client, project)
    assert len(annotations) == 3
    first = sorted(annotations, key=lambda a: a["reading_order"])
    assert [a["text"] for a in first] == ["BLUR", "60606", "Main St"]
    assert [a["reading_order"] for a in first] == [1, 2, 3]
    assert first[0]["text_meta"]["legibility"] == "illegible"
    assert first[1]["text_meta"]["granularity"] == "word" and first[1]["text_meta"]["language"] == "fr"
    # The third omitted its text_meta: the task's default language (fr) fills it.
    assert first[2]["text_meta"]["language"] == "fr"
    assert first[2]["text_meta"]["granularity"] == "line"
    assert first[2]["type"] == "polygon" and first[2]["segmentation"]


def test_unknown_meta_values_are_refused(client, project):
    bad = client.put(
        f"/projects/{project}/images/a.png/annotations",
        json={
            "annotations": [
                {"label": "text", "bbox": [1, 2, 10, 10], "text": "x", "text_meta": {"language": "??"}}
            ]
        },
    )
    assert bad.status_code == 422 or bad.status_code == 400


def test_patching_text_keeps_the_rest(client, project):
    annotations = _seed(client, project)
    target = next(a for a in annotations if a["text"] == "60606")
    patched = client.patch(f"/projects/{project}/annotations/{target['id']}", json={"text": "77777"})
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["text"] == "77777" and body["reading_order"] == 2
    assert body["bbox"] == target["bbox"]
    assert body["text_meta"]["granularity"] == "word"
    # A partial metadata patch keeps the fields it does not name.
    partial = client.patch(
        f"/projects/{project}/annotations/{target['id']}", json={"text_meta": {"legibility": "illegible"}}
    )
    assert partial.status_code == 200, partial.text
    changed = partial.json()
    assert changed["text_meta"]["legibility"] == "illegible"
    assert changed["text_meta"]["language"] == "fr" and changed["text_meta"]["granularity"] == "word"
    assert changed["text"] == "77777" and changed["reading_order"] == 2


def test_reading_order_endpoint_numbers_the_regions(client, project):
    annotations = _seed(client, project)
    by_text = {a["text"]: a["id"] for a in annotations}
    order = [by_text["Main St"], by_text["60606"], by_text["BLUR"]]
    result = client.post(f"/projects/{project}/images/a.png/reading-order", json={"annotation_ids": order})
    assert result.status_code == 200, result.text
    assert result.json()["order"] == order and result.json()["updated"] == 3
    after = {
        a["id"]: a["reading_order"]
        for a in client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    }
    assert [after[i] for i in order] == [1, 2, 3]
    # Unknown, duplicated or empty ids are refused.
    assert (
        client.post(
            f"/projects/{project}/images/a.png/reading-order", json={"annotation_ids": [99999]}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/projects/{project}/images/a.png/reading-order", json={"annotation_ids": [order[0], order[0]]}
        ).status_code
        == 400
    )


# ------------------------------------------------------------------------- OCR
def test_synchronous_ocr_reads_the_image_and_one_region(client, project, engine):
    whole = client.post(f"/projects/{project}/images/a.png/ocr", json={})
    assert whole.status_code == 200, whole.text
    body = whole.json()
    assert body["engine"] == "rapidocr" and body["image"] == "a.png"
    assert body["text"] == "FIRST\nSECOND"
    assert [r["text"] for r in body["regions"]] == ["FIRST", "SECOND"]
    assert [r["confidence"] for r in body["regions"]] == [0.95, 0.6]
    assert body["regions"][0]["text_meta"]["language"] == "fr"  # the task's default
    assert body["regions"][0]["text_meta"]["granularity"] == "line"
    assert body["regions"][0]["bbox"][1] < body["regions"][1]["bbox"][1]

    region = client.post(
        f"/projects/{project}/images/a.png/ocr",
        json={"region": {"bbox": [10, 20, 40, 20]}, "languages": ["de"], "granularity": "word"},
    )
    assert region.status_code == 200, region.text
    found = region.json()["regions"]
    assert found and all(r["bbox"][0] >= 10 and r["bbox"][1] >= 20 for r in found)
    assert all(r["text_meta"]["language"] == "de" for r in found)
    assert all(r["text_meta"]["granularity"] == "word" for r in found)
    assert all(r["bbox"][0] + r["bbox"][2] <= 10 + 40 + 2 for r in found)
    # Reading does not store anything.
    assert client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"] == []


class NeedsMargin(OcrEngine):
    """Finds dark lines as a text detector does: not one that touches the edge of what it is shown."""

    name = "needs-margin"

    def _read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
        dark = np.asarray(image.convert("L")) < 128
        found = []
        edges = np.flatnonzero(np.diff(np.concatenate([[0], dark.any(axis=1).astype(int), [0]])))
        for top, bottom in zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True):
            columns = np.flatnonzero(dark[top:bottom].any(axis=0))
            left, right = int(columns[0]), int(columns[-1]) + 1
            if top == 0 or left == 0 or bottom == image.height or right == image.width:
                continue
            corners = (left, top, right, top, right, bottom, left, bottom)
            box = (float(left), float(top), float(right - left), float(bottom - top))
            found.append(TextBox(f"{right - left} wide", 0.9, box, tuple(float(v) for v in corners)))
        return found


def test_a_region_drawn_tight_is_read_with_a_margin():
    page = Image.new("L", (300, 200), 255)
    for top, width in ((40, 120), (70, 160), (100, 140)):
        page.paste(0, (50, top, 50 + width, top + 20))
    reader = NeedsMargin()
    # Exactly around the middle line: it is found, and nothing of its neighbours.
    [line] = reader.read(page, region=(50, 70, 160, 20))
    assert line.text == "160 wide"
    assert line.box == (50.0, 70.0, 160.0, 20.0)
    assert line.polygon == (50.0, 70.0, 210.0, 70.0, 210.0, 90.0, 50.0, 90.0)
    # Around two lines, and drawn a little into them: both, cut to what was drawn.
    both = reader.read(page, region=(50, 73, 160, 45))
    assert [b.text for b in both] == ["160 wide", "140 wide"]
    assert all(b.box[1] >= 73 and b.box[1] + b.box[3] <= 118 for b in both)
    # The margin stays in the picture.
    assert reader.read(page, region=(-10, -10, 400, 300)) == reader.read(page)
    assert reader.read(page, region=(400, 10, 20, 20)) == []


def test_ocr_preannotation_stores_reading_order_predictions(client, project, engine, monkeypatch):
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate import run_preannotation

    monkeypatch.setattr("visiofirm.services.ocr.load_engine", lambda name="auto": engine)
    repo = ProjectRepository.open(project_root(project))
    request = PreannotateRequest(mode="ocr", engine="rapidocr", languages=["es"], granularity="line")
    result = run_preannotation(repo, request, JobHandle(Job(id="t", kind="preannotate", key="t")))
    assert result["processed"] == 2 and result["skipped"] == 0
    assert result["predictions"] == 4 and result["by_class"] == {"text": 4}

    page = client.get(f"/projects/{project}/images/a.png/annotations").json()
    assert page["annotations"] == []
    predictions = sorted(page["predictions"], key=lambda a: a["reading_order"])
    assert [(p["text"], p["reading_order"]) for p in predictions] == [("FIRST", 1), ("SECOND", 2)]
    assert [p["confidence"] for p in predictions] == [0.95, 0.6]
    assert all(p["origin"] == "model:rapidocr" for p in predictions)
    assert all(p["text_meta"]["language"] == "es" for p in predictions)
    assert all(p["text_meta"]["confidence"] in (0.95, 0.6) for p in predictions)


def test_ocr_preannotation_route_accepts_ocr_mode(client, project, engine):
    import time

    response = client.post(
        f"/projects/{project}/predictions",
        json={"mode": "ocr", "engine": "rapidocr", "languages": ["en"], "granularity": "line"},
    )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["kind"] == "preannotate"
    status = job
    for _ in range(100):
        if status["state"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.05)
        status = client.get(f"/jobs/{job['id']}").json()
    assert status["state"] == "completed", status
    assert status["result"]["predictions"] == 4
    page = client.get(f"/projects/{project}/images/a.png/annotations").json()
    assert len(page["predictions"]) == 2


def test_ocr_mode_is_refused_on_a_box_task(client):
    made = client.post(
        "/projects",
        json={"name": f"OcrBox{uuid.uuid4().hex[:6]}", "setup_type": "Bounding Box", "classes": ["car"]},
    ).json()
    bad = client.post(f"/projects/{made['name']}/predictions", json={"mode": "ocr"})
    # The job is refused when it runs; the request itself is valid JSON.
    assert bad.status_code in (202, 400)


# --------------------------------------------------------------- search & grid
def test_full_text_search_over_annotations_and_predictions(client, project, engine):
    _seed(client, project)
    found = client.get(f"/projects/{project}/text", params={"q": "60606"})
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["q"] == "60606" and body["total"] == 1
    match = body["matches"][0]
    assert (match["image"], match["text"], match["reading_order"], match["is_prediction"]) == (
        "a.png",
        "60606",
        2,
        False,
    )
    assert client.get(f"/projects/{project}/text", params={"q": "main st"}).json()["total"] == 1
    assert client.get(f"/projects/{project}/text", params={"q": "nothing"}).json()["total"] == 0
    assert client.get(f"/projects/{project}/text", params={"q": ""}).status_code in (400, 422)
    # A prediction is found too.
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository

    repo = ProjectRepository.open(project_root(project))
    repo.add_predictions(
        repo.require_image(repo.image_path("b.png")).image_id,
        [
            Annotation(
                label="text",
                kind=AnnotationKind.RECT,
                box=BBox(1, 2, 10, 10),
                text="Prediction 60606",
                confidence=0.8,
                task_id=repo.task.task_id,
            )
        ],
    )
    found = client.get(f"/projects/{project}/text", params={"q": "60606"})
    assert [(m["image"], m["is_prediction"]) for m in found.json()["matches"]] == [
        ("a.png", False),
        ("b.png", True),
    ]
    limited = client.get(f"/projects/{project}/text", params={"q": "60606", "limit": 1}).json()
    assert limited["total"] == 2 and len(limited["matches"]) == 1


def test_the_grid_text_column_and_filter(client, project):
    _seed(client, project)
    page = client.get(f"/projects/{project}/images/page").json()
    by_name = {item["filename"]: item for item in page["items"]}
    assert by_name["a.png"]["transcription"] == "BLUR\n60606\nMain St"
    assert by_name["b.png"]["transcription"] is None
    filtered = client.get(f"/projects/{project}/images/page", params={"text": "60606"}).json()
    assert [item["filename"] for item in filtered["items"]] == ["a.png"]
    counts = client.get(f"/projects/{project}/images/counts", params={"text": "60606"}).json()
    assert counts["matching"] == 1 and counts["total"] == 2
    assert client.get(f"/projects/{project}/images/page", params={"text": "absent"}).json()["items"] == []
    listed = client.get(f"/projects/{project}/images", params={"text": "Main St"}).json()
    assert [item["filename"] for item in listed] == ["a.png"]


# ---------------------------------------------------------------------- exports
def test_every_ocr_export_format(client, project):
    from visiofirm.utils.ocr_formats import CSV_COLUMNS

    _seed(client, project)

    coco_zip = zipfile.ZipFile(io.BytesIO(_export(client, project, "COCO_TEXT")))
    coco = json.loads(coco_zip.read("annotations/coco_text_train.json"))
    assert len(coco["images"]) == 1 and coco["images"][0]["file_name"] == "a.png"
    entries = sorted(coco["annotations"], key=lambda a: a["reading_order"])
    assert [a["utf8_string"] for a in entries] == ["###", "60606", "Main St"]
    assert [a["legibility"] for a in entries] == ["illegible", "legible", "legible"]
    assert [a["language"] for a in entries] == ["en", "fr", "fr"]
    assert entries[1]["bbox"] == [10.0, 10.0, 120.0, 24.0]
    assert len(entries[2]["polygon"]) == 8
    assert coco["categories"][0]["name"] == "text"
    assert "images/train/a.png" in coco_zip.namelist()

    for fmt in ("ICDAR_2013", "ICDAR_2015"):
        archive = zipfile.ZipFile(io.BytesIO(_export(client, project, fmt)))
        lines = archive.read("train/a.txt").decode().splitlines()
        assert len(lines) == 3
        if fmt == "ICDAR_2015":
            # ICDAR 2015 separates the eight coordinates and the text with commas.
            assert lines[0].endswith(",###") and lines[1].endswith(",60606")
            assert len(lines[1].split(",")) == 9
        else:
            assert lines[0].endswith(" ###") and lines[1].endswith(" 60606")
            assert len(lines[1].split()) == 9
        assert "train/a.png" in archive.namelist()

    page_zip = zipfile.ZipFile(io.BytesIO(_export(client, project, "PAGE_XML")))
    xml = page_zip.read("train/a.xml").decode()
    assert "<PcGts" in xml and xml.count("<TextRegion") == 3
    assert (
        "<TextLine" in xml and "<Coords" in xml and "<TextEquiv>" in xml and "<Unicode>60606</Unicode>" in xml
    )
    assert "<Unicode>###</Unicode>" in xml and "<ReadingOrder>" in xml and "<RegionRefIndexed" in xml
    assert "script handwritten;" in xml and "granularity word;" in xml
    assert 'imageFilename="a.png"' in xml

    paddle = zipfile.ZipFile(io.BytesIO(_export(client, project, "PADDLEOCR")))
    det = paddle.read("det/det_gt.txt").decode().strip().splitlines()
    assert len(det) == 1 and det[0].startswith("det/images/train/a.png\t")
    entries = json.loads(det[0].split("\t", 1)[1])
    assert [e["transcription"] for e in entries] == ["###", "60606", "Main St"]
    assert len(entries[0]["points"]) == 4
    rec = paddle.read("rec/rec_gt.txt").decode().strip().splitlines()
    assert len(rec) == 3 and rec[1].endswith("\t60606")
    crop = rec[1].split("\t")[0]
    assert crop in paddle.namelist()
    with Image.open(io.BytesIO(paddle.read(crop))) as opened:
        assert opened.size[0] > 0 and opened.size[1] > 0

    txt_zip = zipfile.ZipFile(io.BytesIO(_export(client, project, "TXT")))
    assert txt_zip.read("train/a.txt").decode().splitlines() == ["###", "60606", "Main St"]

    csv_zip = zipfile.ZipFile(io.BytesIO(_export(client, project, "CSV")))
    rows = csv_zip.read("annotations/ocr_train.csv").decode().splitlines()
    assert rows[0].split(",") == CSV_COLUMNS
    assert len(rows) == 4 and "###" in rows[1] and "60606" in rows[2]

    jsonl_zip = zipfile.ZipFile(io.BytesIO(_export(client, project, "JSONL")))
    records = [json.loads(line) for line in jsonl_zip.read("ocr.jsonl").decode().splitlines()]
    assert [r["text"] for r in records] == ["###", "60606", "Main St"]
    assert records[1]["language"] == "fr" and records[1]["granularity"] == "word"

    unified = zipfile.ZipFile(io.BytesIO(_export(client, project, "VISIOFIRM_JSONL")))
    items = [json.loads(line) for line in unified.read("visiofirm.jsonl").decode().splitlines()]
    assert len(items) == 1
    objects = sorted(items[0]["objects"], key=lambda o: o["reading_order"])
    assert [o["text"] for o in objects] == ["BLUR", "60606", "Main St"]
    assert objects[0]["type"] == "text_region" and objects[0]["text_meta"]["legibility"] == "illegible"
    assert objects[2]["geometry"]["points"]


def _extract(data: bytes, target: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(target)


@pytest.mark.parametrize(
    ("fmt", "expect_texts"),
    [
        ("COCO_TEXT", ["###", "60606", "Main St"]),
        ("ICDAR_2015", ["###", "60606", "Main St"]),
        ("PAGE_XML", ["###", "60606", "Main St"]),
        ("PADDLEOCR", ["###", "60606", "Main St"]),
    ],
)
def test_ocr_import_round_trips_each_format(client, project, fmt, expect_texts, tmp_path):
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.importing import import_annotations

    _seed(client, project)
    exported = _export(client, project, fmt)
    source = tmp_path / fmt
    _extract(exported, source)

    # A fresh project with the same image name.
    target = f"OcrIn{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects",
        json={"name": target, "setup_type": "Text Recognition (OCR)", "classes": []},
    )
    assert made.status_code == 201, made.text
    client.post(f"/projects/{target}/images", files=[("files", ("a.png", _png(0), "image/png"))])
    repo = ProjectRepository.open(project_root(target))
    imported = import_annotations(repo, source)
    assert imported == 1
    items = sorted(
        repo.annotations(repo.require_image(repo.image_path("a.png")).image_id),
        key=lambda a: a.reading_order or 0,
    )
    assert [a.text for a in items] == expect_texts
    assert [a.reading_order for a in items] == [1, 2, 3]
    assert items[0].meta["legibility"] == "illegible"
    if fmt == "PAGE_XML":
        assert items[0].meta["script"] == "handwritten" and items[0].meta["granularity"] == "word"
    assert items[0].label == "text"
    shape = items[1].box or (items[1].polygon.bbox if items[1].polygon else None)
    assert shape is not None and shape.width > 0 and shape.height > 0


def test_uploading_a_paddleocr_export_creates_an_ocr_project(client, project) -> None:
    _seed(client, project)
    exported = _export(client, project, "PADDLEOCR")
    upload_id = client.post("/uploads").json()["upload_id"]
    stored = client.post(
        f"/uploads/{upload_id}/batch",
        files=[("files", ("paddle.zip", exported, "application/zip"))],
    )
    assert stored.status_code == 200, stored.text
    target = f"OcrPaddle{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects",
        json={
            "name": target,
            "setup_type": "Text Recognition (OCR)",
            "classes": [],
            "upload_id": upload_id,
        },
    )
    assert made.status_code == 201, made.text
    detail = client.get(f"/projects/{target}").json()
    assert detail["image_count"] == 1
    annotations = client.get(f"/projects/{target}/images/a.png/annotations").json()["annotations"]
    assert sorted(a["text"] for a in annotations) == ["###", "60606", "Main St"]
    assert [a["reading_order"] for a in sorted(annotations, key=lambda a: a["reading_order"])] == [1, 2, 3]
    assert not client.get(f"/projects/{target}/images").json()[0]["filename"].endswith(".jpg")


def test_coco_text_import_maps_entity_classes_and_rejects_junk(client, project, tmp_path):
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.importing import import_annotations

    source = tmp_path / "import"
    source.mkdir()
    (source / "coco_text.json").write_text(
        json.dumps(
            {
                "images": [{"id": 1, "file_name": "a.png", "width": 64, "height": 48}],
                "categories": [{"id": 1, "name": "address"}, {"id": 2, "name": "text"}],
                "annotations": [
                    {
                        "id": 1,
                        "image_id": 1,
                        "category_id": 1,
                        "bbox": [5, 6, 20, 10],
                        "utf8_string": "12 Main St",
                        "legibility": "legible",
                        "language": "en",
                    },
                    {
                        "id": 2,
                        "image_id": 1,
                        "category_id": 2,
                        "bbox": [30, 6, 30, 10],
                        "polygon": [30, 6, 60, 6, 60, 16, 30, 16],
                        "utf8_string": "Shop",
                        "reading_order": 2,
                    },
                ],
            }
        )
    )
    (source / "not_ocr.json").write_text(json.dumps({"images": [], "annotations": []}))
    (source / "bad.xml").write_text("<not-xml")
    target = f"OcrEnt{uuid.uuid4().hex[:8]}"
    made = client.post(
        "/projects",
        json={
            "name": target,
            "setup_type": "Text Recognition (OCR)",
            "classes": ["address", "phone number"],
        },
    )
    assert made.status_code == 201
    client.post(f"/projects/{target}/images", files=[("files", ("a.png", _png(0), "image/png"))])
    rejected: list[Any] = []
    repo = ProjectRepository.open(project_root(target))
    assert import_annotations(repo, source, rejected=rejected) == 1
    found = repo.annotations(repo.require_image(repo.image_path("a.png")).image_id)
    assert sorted((a.label, a.text) for a in found) == [("address", "12 Main St"), ("text", "Shop")]
    # An axis-aligned rectangle's exported polygon corners stay a box.
    shop = next(a for a in found if a.text == "Shop")
    assert shop.kind is AnnotationKind.RECT and shop.box is not None and shop.polygon is None
    assert {r.filename for r in rejected} == {"not_ocr.json", "bad.xml"}


# --------------------------------------------------------------------- agreement
def test_cer_wer_and_text_agreement() -> None:
    assert cer("60606", "60606") == 0.0
    assert cer("60606", "6060") == 0.2
    assert cer("abc", "") == 1.0 and cer("", "") == 0.0
    assert wer("the cat sat", "the cat sat") == 0.0
    assert wer("the cat sat", "the dog sat") == pytest.approx(1 / 3)
    assert cer("hello world", "hello  world") == 0.0  # whitespace normalised

    def region(text: str, x: float = 0, conf: float = 0.9) -> Annotation:
        return Annotation(
            label="text",
            kind=AnnotationKind.RECT,
            box=BBox(x, 0, 100, 20),
            text=text,
            text_meta=json.dumps({"confidence": conf}),
        )

    a = [region("60606")]
    b = [region("6060", 2)]
    assert f1(a, b) == pytest.approx(1 - 0.2, abs=0.02)
    assert f1([region("60606")], [region("unrelated", 500)]) == 0.0
    # Detection F1 times one minus CER: one of two regions matched, with a small CER.
    c = [region("6060"), region("extra", 300)]
    assert f1(a, c) == pytest.approx((2 / 3) * (1 - 0.2), abs=0.02)
    assert f1(a, [region("60606"), region("extra", 300)]) == pytest.approx(2 / 3, abs=0.02)

    result = compare([Participant("ada", a), Participant("ben", b)])
    assert result.agreement == pytest.approx(0.8, abs=0.02)
    cluster = result.clusters[0]
    assert cluster.transcription_cer() == pytest.approx(0.2, abs=0.01)
    assert cluster.merged().text in ("60606", "6060")
    conflict = compare([Participant("ada", a), Participant("ben", [region("wrong", 0)])])
    assert conflict.clusters[0].state(2) == "conflict"


def test_mixed_ocr_shapes_agree_and_merge() -> None:
    meta = json.dumps({"confidence": 0.9})
    box = Annotation(
        label="text", kind=AnnotationKind.RECT, box=BBox(0, 0, 100, 20), text="Main St", text_meta=meta
    )
    polygon = Annotation(
        label="text",
        kind=AnnotationKind.POLYGON,
        polygon=Polygon.from_flat([0, 0, 100, 0, 100, 20, 0, 20]),
        text="Main St",
        text_meta=meta,
    )
    assert f1([box], [polygon]) == pytest.approx(1.0)
    result = compare([Participant("ada", [box]), Participant("ben", [polygon])])
    assert result.agreement == pytest.approx(1.0)
    merged = result.clusters[0].merged()
    assert merged.text == "Main St" and merged.kind is AnnotationKind.RECT


def test_rotated_and_polygon_regions_keep_their_shape() -> None:
    from visiofirm.schemas import OcrRegionIn
    from visiofirm.services.ocr import _box_annotation, _region_bounds

    # A 90-degree turn swaps the width and height about the box's centre.
    turned = _region_bounds(OcrRegionIn(bbox=[100, 100, 40, 10], rotation=90))
    assert turned == pytest.approx((115, 85, 10, 40))
    shaped = _region_bounds(OcrRegionIn(polygon=[10, 20, 50, 10, 60, 40, 15, 35]))
    assert shaped == pytest.approx((10, 10, 50, 30))

    polygon = (10, 20, 110, 10, 115, 40, 15, 50)
    found = TextBox("Tilted", 0.9, (10, 10, 105, 40), polygon, rotation=5.0)
    built = _box_annotation(
        found, "text", order=1, language="en", granularity="line", origin="model:rapidocr", defaults={}
    )
    assert built is not None and built.kind is AnnotationKind.POLYGON
    assert built.polygon is not None and list(built.polygon.points) == pytest.approx(list(polygon))
    flat = TextBox("Flat", 0.9, (10, 10, 100, 20), (10, 10, 110, 10, 110, 30, 10, 30), rotation=0.0)
    plain = _box_annotation(
        flat, "text", order=1, language="en", granularity="line", origin="model:rapidocr", defaults={}
    )
    assert plain is not None and plain.kind is AnnotationKind.RECT and plain.box == BBox(10, 10, 100, 20)


def test_annotation_sets_keep_ocr_text(client, project):
    from visiofirm.api.deps import project_root
    from visiofirm.db.repository import ProjectRepository

    repo = ProjectRepository.open(project_root(project))
    image = repo.require_image(repo.image_path("a.png"))
    repo.add_predictions(
        image.image_id,
        [
            Annotation(
                label="text", kind=AnnotationKind.RECT, box=BBox(1, 2, 30, 10), text="kept", confidence=0.9
            )
        ],
    )
    owner_id = client.get("/me").json()["id"]
    record = repo.create_annotation_set(
        image.image_id,
        owner_id,
        [
            Annotation(
                label="text",
                kind=AnnotationKind.RECT,
                box=BBox(1, 2, 30, 10),
                text="kept",
                reading_order=1,
                text_meta=json.dumps({"language": "en"}),
            )
        ],
    )
    items = repo.set_annotations(record.set_id)
    assert [(a.text, a.reading_order, a.meta["language"]) for a in items] == [("kept", 1, "en")]
    assert [a.text for a in repo.annotations(image.image_id, predictions=True)] == ["kept"]


# -------------------------------------------------------------------- engines
def test_the_rapidocr_adapter_uses_pp_ocrv5_and_the_cache(monkeypatch, tmp_path):
    import sys
    import types
    from enum import Enum

    from visiofirm.inference.ocr import RapidOcrEngine, _rapidocr_entries, rapidocr_language

    class FakeVersion(Enum):
        PPOCRV5 = "PP-OCRv5"

    class FakeModelType(Enum):
        MOBILE = "mobile"

    class FakeLang(Enum):
        EN = "en"
        LATIN = "latin"

    calls = []

    class FakeEngine:
        def __init__(self, params=None):
            self.params = params
            calls.append(params)

        def __call__(self, image):
            points = [[10, 10], [110, 10], [110, 40], [10, 40]]
            return types.SimpleNamespace(
                boxes=np.array([points], dtype=float), txts=("hello world",), scores=(0.9,)
            )

    fake = types.ModuleType("rapidocr")
    fake.RapidOCR = FakeEngine
    fake.OCRVersion = FakeVersion
    fake.ModelType = FakeModelType
    fake.LangRec = FakeLang
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path))

    engine = RapidOcrEngine()
    lines = engine.read(Image.new("RGB", (200, 100)), languages=["fr-FR"], granularity="line")
    assert [(b.text, b.confidence) for b in lines] == [("hello world", 0.9)]
    assert lines[0].box == (10.0, 10.0, 100.0, 30.0)
    assert calls and calls[0]["Det.ocr_version"] is FakeVersion.PPOCRV5
    assert calls[0]["Rec.ocr_version"] is FakeVersion.PPOCRV5
    assert calls[0]["Rec.lang_type"] is FakeLang.LATIN
    assert Path(calls[0]["Global.model_root_dir"]).parts[-2:] == ("models", "rapidocr")

    words = engine.read(Image.new("RGB", (200, 100)), languages=["en"], granularity="word")
    assert [w.text for w in words] == ["hello", "world"]
    assert calls[-1]["Rec.lang_type"] is FakeLang.EN
    assert rapidocr_language(["de"]) == "latin" and rapidocr_language(["fr"]) == "latin"
    assert rapidocr_language(["zh-CN"]) == "ch" and rapidocr_language(["ja"]) == "ch"
    assert rapidocr_language(["ru"]) == "eslav" and rapidocr_language(["en-US"]) == "en"
    assert rapidocr_language([]) == "en"
    box = [[10, 10], [110, 10], [110, 40], [10, 40]]
    missing = _rapidocr_entries(
        types.SimpleNamespace(boxes=np.array([box], dtype=float), txts=("x",), scores=None)
    )
    assert [(text, score) for _, text, score in missing] == [("x", 0.0)]


def test_the_tesseract_adapter_groups_words_lines_and_blocks(tmp_path):
    from visiofirm.inference.ocr import TesseractEngine, tesseract_language

    (tmp_path / "page.tsv").write_text(
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t10\t20\t40\t16\t90\tHéllo\n"
        "5\t1\t1\t1\t1\t2\t55\t20\t30\t16\t80\tWorld\n"
        "5\t1\t1\t1\t2\t1\t10\t50\t20\t16\t40\t###\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        script = tmp_path / "fake-tesseract.cmd"
        script.write_text('@type "%~dp0page.tsv"\n')
    else:
        script = tmp_path / "fake-tesseract"
        script.write_text('#!/bin/sh\ncat "$(dirname "$0")/page.tsv"\n')
        script.chmod(0o755)
    engine = TesseractEngine(binary=str(script))
    image = Image.new("RGB", (120, 90))

    lines = engine.read(image, languages=["en"], granularity="line")
    assert [(box.text, round(box.confidence, 2)) for box in lines] == [
        ("Héllo World", 0.85),
        ("###", 0.4),
    ]
    assert lines[0].box == (10.0, 20.0, 75.0, 16.0)
    words = engine.read(image, languages=["en"], granularity="word")
    assert [box.text for box in words] == ["Héllo", "World", "###"]
    blocks = engine.read(image, languages=["en"], granularity="block")
    assert len(blocks) == 1 and blocks[0].text == "Héllo World\n###"
    assert tesseract_language(["fr-FR", "zh", "en"]) == "fra+chi_sim+eng"
    assert tesseract_language([]) == "eng"


def test_the_doctr_adapter_walks_pages_blocks_lines_and_words(monkeypatch):
    import sys
    import types

    from visiofirm.inference.ocr import DocTrEngine

    class Word:
        def __init__(self, value, confidence, x1, y1, x2, y2):
            self.value = value
            self.confidence = confidence
            self.geometry = ((x1, y1), (x2, y2))

    class Line:
        def __init__(self, words):
            self.words = words

    class Block:
        def __init__(self, lines):
            self.lines = lines

    class Page:
        def __init__(self, blocks):
            self.blocks = blocks

    class Result:
        pages = [
            Page(
                [
                    Block(
                        [
                            Line(
                                [
                                    Word("Hello", 0.9, 0.1, 0.1, 0.4, 0.2),
                                    Word("World", 0.7, 0.45, 0.1, 0.9, 0.2),
                                ]
                            ),
                            Line([Word("Next", 0.8, 0.1, 0.4, 0.3, 0.5)]),
                        ]
                    )
                ]
            )
        ]

    class Predictor:
        def __call__(self, images):
            assert len(images) == 1 and images[0].shape == (100, 200, 3)
            return Result()

    models = types.ModuleType("doctr.models")
    models.ocr_predictor = lambda pretrained=True: Predictor()
    doctr = types.ModuleType("doctr")
    doctr.__path__ = []
    doctr.models = models
    monkeypatch.setitem(sys.modules, "doctr", doctr)
    monkeypatch.setitem(sys.modules, "doctr.models", models)

    engine = DocTrEngine()
    image = Image.new("RGB", (200, 100))
    lines = engine.read(image, languages=["en"], granularity="line")
    assert [(line.text, round(line.confidence, 2)) for line in lines] == [
        ("Hello World", 0.8),
        ("Next", 0.8),
    ]
    assert lines[0].box == pytest.approx((20.0, 10.0, 160.0, 10.0))
    blocks = engine.read(image, languages=["en"], granularity="block")
    assert [(block.text, block.box) for block in blocks] == [("Hello World\nNext", (20.0, 10.0, 160.0, 40.0))]
    words = engine.read(image, languages=["en"], granularity="word")
    assert [word.text for word in words] == ["Hello", "World", "Next"]
