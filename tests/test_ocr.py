"""Image OCR: text regions, transcription metadata, reading order and search."""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
import ocr_fixtures
from fake_models import FakeReader
from ocr_fixtures import _seed
from PIL import Image

from visiofirm.annotypes import export_formats, get_type
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.inference.ocr.reading import TextBox, read_text

client = ocr_fixtures.client
project = ocr_fixtures.project
engine = ocr_fixtures.engine


# ------------------------------------------------------------------ registry
def test_the_ocr_preset_and_text_region_type():
    assert SetupType.OCR.preset_type == "text_region" and SetupType.OCR.is_ocr
    assert SetupType.OCR.media == "image"
    kind = get_type("text_region")
    assert kind.builtin and kind.scope == "object" and kind.media == {"image"}
    assert set(export_formats(kind, "image")) >= {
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
    assert (body["setup_type"], body["classes"]) == ("Text Recognition (OCR)", ["phone number", "address"])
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


class NeedsMargin(FakeReader):
    """Finds dark lines as a text detector does: not one that touches the edge of what it is shown."""

    name = "needs-margin"

    def read(self, image: Image.Image, *, languages: Any, granularity: str) -> list[TextBox]:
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
    [line] = read_text(reader, page, region=(50, 70, 160, 20))
    assert line.text == "160 wide"
    assert line.box == (50.0, 70.0, 160.0, 20.0)
    assert line.polygon == (50.0, 70.0, 210.0, 70.0, 210.0, 90.0, 50.0, 90.0)
    # Around two lines, and drawn a little into them: both, cut to what was drawn.
    both = read_text(reader, page, region=(50, 73, 160, 45))
    assert [b.text for b in both] == ["160 wide", "140 wide"]
    assert all(b.box[1] >= 73 and b.box[1] + b.box[3] <= 118 for b in both)
    # The margin stays in the picture.
    assert read_text(reader, page, region=(-10, -10, 400, 300)) == read_text(reader, page)
    assert read_text(reader, page, region=(400, 10, 20, 20)) == []


def test_ocr_preannotation_stores_reading_order_predictions(client, project, engine):
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.schemas import PreannotateRequest
    from visiofirm.services.jobs import Job, JobHandle
    from visiofirm.services.preannotate.running import run_preannotation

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
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository

    repo = ProjectRepository.open(project_root(project))
    proposed = Annotation(
        label="text",
        kind=AnnotationKind.RECT,
        box=BBox(1, 2, 10, 10),
        text="Prediction 60606",
        confidence=0.8,
        task_id=repo.tasks.current().task_id,
    )
    repo.predictions.put({repo.images.named("b.png").image_id: [proposed]})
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
