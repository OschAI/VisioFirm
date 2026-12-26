"""Semantic Segmentation over the HTTP API: label PNGs, review, versions, export and import."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import semantic_fixtures
from PIL import Image
from png_headers import claimed_png
from semantic_fixtures import CLASSES, HEIGHT, WIDTH, _label_map, _picture, _png, _put_mask
from sqlalchemy import func, select

from visiofirm.annotypes import get_type
from visiofirm.core.versions import to_annotations
from visiofirm.db.engine import connection
from visiofirm.db.tables import annotation_blob
from visiofirm.domain import AnnotationKind, Mask, SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.services import semantic

client = semantic_fixtures.client
project = semantic_fixtures.project


# ------------------------------------------------------------------ the API
def test_a_label_png_is_saved_as_one_mask_per_class_and_served_back(client, project) -> None:
    saved = _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    assert saved.status_code == 200, saved.text
    annotations = client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    assert sorted(a["label"] for a in annotations) == ["road", "sky"]
    sky = next(a for a in annotations if a["label"] == "sky")
    assert (
        sky["type"] == "mask" and sky["mask"]["size"] == [HEIGHT, WIDTH] and sky["bbox"] == [0, 0, WIDTH, 10]
    )
    back = client.get(f"/projects/{project}/images/a.png/mask")
    assert back.headers["content-type"] == "image/png"
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(back.content))), _label_map())


def test_saved_masks_never_overlap(client, project) -> None:
    everything = Mask.from_values({"size": [HEIGHT, WIDTH], "counts": [0, HEIGHT * WIDTH]}).as_values()
    top = semantic.encode(_label_map() == 1).as_values()
    saved = client.put(
        f"/projects/{project}/images/b.png/annotations",
        json={"annotations": [{"label": "sky", "mask": top}, {"label": "road", "mask": everything}]},
    )
    assert saved.status_code == 200, saved.text
    found = client.get(f"/projects/{project}/images/b.png/annotations").json()["annotations"]
    areas = {a["label"]: Mask.from_values(a["mask"]).area for a in found}
    assert areas == {"sky": 10 * WIDTH, "road": (HEIGHT - 10) * WIDTH}
    wrong = client.put(
        f"/projects/{project}/images/b.png/annotations",
        json={"annotations": [{"label": "sky", "mask": {"size": [2, 2], "counts": [0, 4]}}]},
    )
    assert wrong.status_code == 400
    shapeless = client.put(
        f"/projects/{project}/images/b.png/annotations", json={"annotations": [{"label": "sky"}]}
    )
    assert shapeless.status_code in (400, 422)


def test_a_mask_is_not_patched_on_its_own(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    sky = next(
        a
        for a in client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
        if a["label"] == "sky"
    )
    # Relabelled alone, sky would become a second road mask beside the first.
    patched = client.patch(f"/projects/{project}/annotations/{sky['id']}", json={"label": "road"})
    assert patched.status_code == 400 and "saving the image's annotations" in patched.text
    labels = [
        a["label"] for a in client.get(f"/projects/{project}/images/a.png/annotations").json()["annotations"]
    ]
    assert sorted(labels) == ["road", "sky"]


def test_a_label_png_claiming_a_huge_size_is_refused_before_decoding(client, project) -> None:
    bomb = _put_mask(client, project, "b.png", claimed_png(20_000, 20_000))
    assert bomb.status_code == 400, bomb.text
    with pytest.raises(ValidationFailed, match="size of its image"):
        semantic.read_label_png(claimed_png(5_000, 5_000), HEIGHT, WIDTH)


def test_predictions_are_reviewed_and_accepted_like_any_others(client, project) -> None:
    proposal = semantic.encode(_label_map() == 2).as_values()
    put = client.put(
        f"/projects/{project}/images/b.png/predictions",
        json={"predictions": [{"label": "car", "mask": proposal, "confidence": 0.7}]},
    )
    assert put.status_code == 200, put.text
    proposed = client.get(f"/projects/{project}/images/b.png/mask", params={"predictions": True})
    assert (np.asarray(Image.open(io.BytesIO(proposed.content)))[20:] == 3).all()


def test_mask_routes_are_for_semantic_projects_only(client) -> None:
    client.post("/projects", json={"name": "Boxes", "setup_type": "Bounding Box", "classes": ["a"]})
    client.post("/projects/Boxes/images", files=[("files", ("a.png", _picture(), "image/png"))])
    assert client.get("/projects/Boxes/images/a.png/mask").status_code == 400


def test_export_as_label_pngs_and_coco_stuff_and_import_them_back(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    _put_mask(client, project, "b.png", _png(_label_map(), "P"))
    archives = {}
    for fmt in ("MASK", "COCO"):
        body = {"format": fmt, "split_choices": ["train"], "split_ratios": {"train": 100}}
        response = client.post(f"/projects/{project}/exports", json=body)
        assert response.status_code == 200, response.text
        archives[fmt] = response.content
    with zipfile.ZipFile(io.BytesIO(archives["MASK"])) as archive:
        classes = json.loads(archive.read("classes.json"))
        label_png = archive.read("train/labels/a.png")
        assert "train/images/a.png" in archive.namelist()
    assert [c["name"] for c in classes] == ["unlabelled", *CLASSES] and classes[1]["color"] == [128, 0, 0]
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(label_png))), _label_map())
    with zipfile.ZipFile(io.BytesIO(archives["COCO"])) as archive:
        coco = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith(".json"))))
    sky = next(a for a in coco["annotations"] if coco["categories"][a["category_id"] - 1]["name"] == "sky")
    assert sky["area"] == 10 * WIDTH and sky["segmentation"]["size"] == [HEIGHT, WIDTH]

    # Both read back, onto projects whose classes come in another order.
    for fmt, data in archives.items():
        name = f"Again{fmt}"
        made = client.post(
            "/projects",
            json={"name": name, "setup_type": "Semantic Segmentation", "classes": ["car", "road", "sky"]},
        )
        assert made.status_code == 201
        upload = client.post("/uploads").json()["upload_id"]
        client.put(
            f"/uploads/{upload}/chunks",
            files={"chunk": ("data.zip", data)},
            data={"file_id": "f0", "chunk_index": 0},
        )
        client.post(
            f"/uploads/{upload}/files", data={"file_id": "f0", "filename": "data.zip", "total_chunks": 1}
        )
        ingested = client.post(f"/projects/{name}/imports", json={"upload_id": upload})
        assert ingested.status_code in (200, 202), ingested.text
        images = client.get(f"/projects/{name}/images").json()
        assert sorted(i["filename"] for i in images) == ["a.png", "b.png"], fmt
        found = client.get(f"/projects/{name}/images/a.png/annotations").json()["annotations"]
        assert {a["label"]: Mask.from_values(a["mask"]).area for a in found} == {
            "sky": 10 * WIDTH,
            "road": 10 * WIDTH,
        }, fmt


def test_a_version_keeps_the_pixels(client, project) -> None:
    """A commit holds the label map itself: a hole inside the same bounds is a change, and a tag exports it."""
    at = f"/projects/{project}"
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    assert client.post(f"{at}/versions/commits", json={"message": "As labelled"}).status_code == 201
    assert client.post(f"{at}/versions/tags", json={"name": "first"}).status_code == 201

    holed = _label_map()
    holed[3:6, 4:8] = 0
    assert _put_mask(client, project, "a.png", _png(holed, "P")).status_code == 200

    def kept() -> int:
        with connection() as conn:
            return conn.execute(select(func.count()).select_from(annotation_blob)).scalar_one()

    before = kept()
    changes = client.get(f"{at}/versions/diff").json()
    assert changes["summary"]["images_changed"] == 1 and changes["summary"]["moved"] == 1
    assert (
        client.get(f"{at}/versions/diff", params={"from": "main", "to": "first"}).json()["summary"]
        == (changes["summary"])
    )
    assert kept() == before  # looking stores no pixels

    body = {"format": "MASK", "split_choices": ["train"], "split_ratios": {"train": 100}}
    for ref, expected in (("first", _label_map()), ("main", holed)):
        response = client.post(f"{at}/exports", json={**body, "ref": ref})
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            exported = Image.open(io.BytesIO(archive.read("train/labels/a.png")))
            assert np.array_equal(np.asarray(exported), expected), ref


def test_a_version_from_1_6_without_pixels_says_so() -> None:
    with pytest.raises(ValidationFailed, match="before VisioFirm 2.0"):
        to_annotations([{"label": "sky", "kind": "mask", "bbox": [0, 0, 5, 5]}])


def _ingest(client, name: str, data: bytes):
    upload = client.post("/uploads").json()["upload_id"]
    client.put(
        f"/uploads/{upload}/chunks",
        files={"chunk": ("data.zip", data)},
        data={"file_id": "f0", "chunk_index": 0},
    )
    client.post(f"/uploads/{upload}/files", data={"file_id": "f0", "filename": "data.zip", "total_chunks": 1})
    return client.post(f"/projects/{name}/imports", json={"upload_id": upload})


def test_one_malformed_coco_mask_is_skipped_not_the_import(client, project) -> None:
    _put_mask(client, project, "a.png", _png(_label_map(), "P"))
    exported = client.post(
        f"/projects/{project}/exports",
        json={"format": "COCO", "split_choices": ["train"], "split_ratios": {"train": 100}},
    ).content
    rebuilt = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported)) as source, zipfile.ZipFile(rebuilt, "w") as target:
        for member in source.namelist():
            data = source.read(member)
            if member.endswith(".json"):
                coco = json.loads(data)
                image_id = next(i["id"] for i in coco["images"] if i["file_name"].endswith("a.png"))
                car = next(c["id"] for c in coco["categories"] if c["name"] == "car")
                bad = {"image_id": image_id, "category_id": car, "iscrowd": 0, "bbox": [0, 0, 1, 1]}
                coco["annotations"] += [
                    {**bad, "id": 9001, "segmentation": [[0, 0, 5, 0, 5]]},
                    {**bad, "id": 9002, "segmentation": {"size": [HEIGHT, WIDTH], "counts": [3, 4]}},
                ]
                data = json.dumps(coco).encode()
            target.writestr(member, data)
    made = client.post(
        "/projects", json={"name": "Malformed", "setup_type": "Semantic Segmentation", "classes": CLASSES}
    )
    assert made.status_code == 201
    ingested = _ingest(client, "Malformed", rebuilt.getvalue())
    assert ingested.status_code in (200, 202), ingested.text
    found = client.get("/projects/Malformed/images/a.png/annotations").json()["annotations"]
    assert sorted(a["label"] for a in found) == ["road", "sky"]


def test_semantic_projects_are_a_setup_type() -> None:
    assert get_type(SetupType("Semantic Segmentation").preset_type).kind is AnnotationKind.MASK
