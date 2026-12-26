"""Text regions in uploads and imports, and their agreement."""

from __future__ import annotations

import json
import uuid
from typing import Any

import ocr_fixtures
import pytest
from ocr_fixtures import _export, _png, _seed

from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.inference.ocr.reading import TextBox
from visiofirm.services.agreement import Participant, cer, compare, f1, wer

client = ocr_fixtures.client
project = ocr_fixtures.project


# ---------------------------------------------------------------- uploads and imports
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
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.imports.project import import_annotations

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
    found = repo.annotations.of_image(repo.images.named("a.png").image_id)
    assert sorted((a.label, a.text) for a in found) == [("address", "12 Main St"), ("address", "Shop")]
    # An axis-aligned rectangle's exported polygon corners stay a box.
    shop = next(a for a in found if a.text == "Shop")
    assert shop.kind is AnnotationKind.RECT and shop.box is not None and shop.polygon is None
    assert {r.filename for r in rejected} == {"not_ocr.json", "bad.xml", "coco_text.json"}
    assert "1 text without a class of the project was given its first, 'address'" in {
        r.reason for r in rejected
    }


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
    from visiofirm.schemas.annotations import TextMeta
    from visiofirm.services.ocr import _region_bounds
    from visiofirm.services.preannotate.text import Reading

    # A 90-degree turn swaps the width and height about the box's centre.
    turned = _region_bounds(OcrRegionIn(bbox=[100, 100, 40, 10], rotation=90))
    assert turned == pytest.approx((115, 85, 10, 40))
    shaped = _region_bounds(OcrRegionIn(polygon=[10, 20, 50, 10, 60, 40, 15, 35]))
    assert shaped == pytest.approx((10, 10, 50, 30))

    polygon = (10, 20, 110, 10, 115, 40, 15, 50)
    found = TextBox("Tilted", 0.9, (10, 10, 105, 40), polygon, rotation=5.0)
    reading = Reading(["en"], "line", TextMeta())
    built = reading.annotation(found, 1, "model:rapidocr")
    assert built is not None and built.kind is AnnotationKind.POLYGON
    assert built.polygon is not None and list(built.polygon.points) == pytest.approx(list(polygon))
    flat = TextBox("Flat", 0.9, (10, 10, 100, 20), (10, 10, 110, 10, 110, 30, 10, 30), rotation=0.0)
    plain = reading.annotation(flat, 1, "model:rapidocr")
    assert plain is not None and plain.kind is AnnotationKind.RECT and plain.box == BBox(10, 10, 100, 20)


def test_annotation_sets_keep_ocr_text(client, project):
    from visiofirm.accounts.access import project_root
    from visiofirm.db.repository import ProjectRepository

    repo = ProjectRepository.open(project_root(project))
    image = repo.images.named("a.png")
    proposed = Annotation(
        label="text", kind=AnnotationKind.RECT, box=BBox(1, 2, 30, 10), text="kept", confidence=0.9
    )
    repo.predictions.put({image.image_id: [proposed]})
    owner_id = client.get("/me").json()["id"]
    record = repo.sets.create(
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
    items = repo.sets.objects(record.set_id)
    assert [(a.text, a.reading_order, a.meta["language"]) for a in items] == [("kept", 1, "en")]
    assert [a.text for a in repo.annotations.of_image(image.image_id, predictions=True)] == ["kept"]
