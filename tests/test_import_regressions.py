"""Regressions in importing, paging and uploading that colleagues reproduced.

In-process (TestClient), so it runs in the fast suite.
"""

from __future__ import annotations

import errno
import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image


def _png(seed: int, size: tuple[int, int] = (100, 200)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Re", "Gression", "regressions", "regressions@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("regressions").id)
    with TestClient(visiofirm.create_app()) as c:
        c.headers["Authorization"] = f"Bearer {key}"
        c.base_url = str(c.base_url) + "/api/v1"
        yield c


def _create(client: TestClient, name: str, setup_type: str, files: list[tuple[str, bytes]]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    stored = client.post(f"/uploads/{upload_id}/batch", files=[("files", f) for f in files])
    assert stored.status_code == 200, stored.text
    response = client.post(
        "/projects",
        json={"name": name, "setup_type": setup_type, "classes": ["car", "person"], "upload_id": upload_id},
    )
    assert response.status_code == 201, response.text
    return response.json()["name"]


def _labels(client: TestClient, project: str, filename: str) -> list[tuple[str, list[float] | None]]:
    body = client.get(f"/projects/{project}/images/{filename}/annotations").json()
    return sorted((a["label"], a.get("bbox")) for a in body["annotations"])


def _coco_with_a_crowd() -> bytes:
    return json.dumps(
        {
            "images": [{"id": 1, "file_name": "crowd.png", "width": 200, "height": 100}],
            "categories": [{"id": 1, "name": "car"}, {"id": 2, "name": "person"}],
            "annotations": [
                {"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 10, 40, 20], "iscrowd": 0},
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 2,
                    "bbox": [60, 20, 50, 30],
                    "iscrowd": 1,
                    "segmentation": {"counts": [0, 10, 90], "size": [100, 200]},
                },
            ],
        }
    ).encode()


def test_a_coco_crowd_mask_imports_its_box(client: TestClient) -> None:
    project = _create(
        client, "CrowdBoxes", "Bounding Box", [("crowd.png", _png(1)), ("labels.json", _coco_with_a_crowd())]
    )
    assert _labels(client, project, "crowd.png") == [
        ("car", [10.0, 10.0, 40.0, 20.0]),
        ("person", [60.0, 20.0, 50.0, 30.0]),
    ]


def test_a_coco_crowd_mask_is_dropped_from_a_polygon_project(client: TestClient) -> None:
    project = _create(
        client,
        "CrowdPolygons",
        "Segmentation",
        [("crowd.png", _png(1)), ("labels.json", _coco_with_a_crowd())],
    )
    assert client.get(f"/projects/{project}/images/crowd.png/annotations").json()["annotations"] == []


def test_yolo_labels_map_through_data_yaml_once(client: TestClient) -> None:
    # data.yaml lists the classes the other way round from the project.
    project = _create(
        client,
        "YoloOrder",
        "Bounding Box",
        [
            ("street.png", _png(2)),
            ("data.yaml", b"names: [person, car]\n"),
            ("street.txt", b"0 0.5 0.5 0.2 0.2\n1 0.25 0.25 0.1 0.1\n"),
        ],
    )
    assert _labels(client, project, "street.png") == [
        ("car", [40.0, 20.0, 20.0, 10.0]),
        ("person", [80.0, 40.0, 40.0, 20.0]),
    ]


def test_the_preview_reads_yolo_names_given_as_a_mapping(client: TestClient) -> None:
    upload_id = client.post("/uploads").json()["upload_id"]
    config = ("files", ("data.yaml", b"names:\n  0: person\n  1: car\n"))
    client.post(f"/uploads/{upload_id}/batch", files=[config])
    preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car,person"})
    assert preview.status_code == 200, preview.text
    assert preview.json()["class_mapping"] == {"person": "person", "car": "car"}


def _upload(client: TestClient, files: list[tuple[str, bytes]]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    stored = client.post(f"/uploads/{upload_id}/batch", files=[("files", f) for f in files])
    assert stored.status_code == 200, stored.text
    return upload_id


def _coco_json(file_name: str, annotations: list[dict], *, categories: bool = True) -> bytes:
    data: dict[str, object] = {
        "images": [{"id": 1, "file_name": file_name, "width": 100, "height": 200}],
        "annotations": [{"image_id": 1, **annotation} for annotation in annotations],
    }
    if categories:
        data["categories"] = [{"id": 1, "name": "car"}, {"id": 2, "name": "person"}]
    return json.dumps(data).encode()


def test_the_preview_and_import_skip_a_coco_caption_file(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    captions = _coco_json(
        "street.png",
        [{"id": i, "caption": f"A car in a street ({i})."} for i in range(1, 4)],
        categories=False,
    )
    instances = _coco_json("street.png", [{"category_id": 1, "bbox": [60, 30, 40, 60]}])
    upload_id = _upload(
        client,
        [("street.png", _png(20)), ("instances.json", instances), ("captions.json", captions)],
    )

    with caplog.at_level(logging.WARNING):
        preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car,person"})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["annotated_images"] == 1
    assert body["coco_files"] == ["instances.json"]
    assert body["class_mapping"] == {"car": "car"}
    assert body["ignored_files"] == [
        {
            "filename": "captions.json",
            "reason": "3 caption entries skipped, no categories",
            "skipped": 3,
            "total": 3,
        }
    ]
    warnings = [r.getMessage() for r in caplog.records if r.name == "visiofirm.services.imports.report"]
    assert warnings == ["captions.json: skipped 3 of 3 annotations (no category_id: 3)"]

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        response = client.post(
            "/projects",
            json={
                "name": "CaptionsSkipped",
                "setup_type": "Bounding Box",
                "classes": ["car", "person"],
                "upload_id": upload_id,
            },
        )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["image_count"] == 1
    assert created["rejected"] == [
        {"filename": "captions.json", "reason": "3 caption entries skipped, no categories", "taken": False}
    ]
    assert _labels(client, created["name"], "street.png") == [("car", [60.0, 30.0, 40.0, 60.0])]
    warnings = [r.getMessage() for r in caplog.records if r.name == "visiofirm.services.imports.report"]
    assert warnings == ["captions.json: skipped 3 of 3 annotations (no category_id: 3)"]


def test_the_preview_passes_over_a_coco_caption_file(client: TestClient) -> None:
    captions = _coco_json("street.png", [{"id": 1, "caption": "A car in a street."}], categories=False)
    upload_id = _upload(client, [("captions.json", captions)])
    preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car,person"})
    assert preview.status_code == 200, preview.text
    assert preview.json()["class_mapping"] == {}


def test_the_preview_reports_unrecognised_annotation_files(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    upload_id = _upload(
        client,
        [
            ("broken.json", b"{not json"),
            ("list.json", b"[]"),
            ("other.json", b'{"foo": 1}'),
            ("data.yaml", b"path: .\n"),
            ("list.yaml", b"- a\n- b\n"),
        ],
    )
    with caplog.at_level(logging.WARNING):
        preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car"})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["coco_files"] == [] and body["yolo_files"] == []
    assert body["class_mapping"] == {}
    ignored = {item["filename"]: item for item in body["ignored_files"]}
    assert set(ignored) == {"broken.json", "list.json", "other.json", "data.yaml", "list.yaml"}
    assert "malformed JSON" in ignored["broken.json"]["reason"]
    assert ignored["list.json"]["reason"] == "an empty list, as a Label Studio file without a task"
    assert ignored["other.json"]["reason"] == "not a COCO file: no images, annotations or categories"
    assert ignored["data.yaml"]["reason"] == "the YOLO config has no class names (names)"
    assert ignored["list.yaml"]["reason"] == "not a YOLO config: expected a mapping"
    assert all(item["skipped"] == 0 and item["total"] == 0 for item in ignored.values())
    warnings = [r.getMessage() for r in caplog.records if r.name == "visiofirm.services.imports.report"]
    assert len(warnings) == 5
    assert all(": ignored (" in message for message in warnings)


def test_the_preview_skips_annotations_without_geometry(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    labels = _coco_json("street.png", [{"category_id": 1}])
    upload_id = _upload(client, [("labels.json", labels)])
    with caplog.at_level(logging.WARNING):
        preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car"})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["annotated_images"] == 0
    assert body["class_mapping"] == {}
    assert body["ignored_files"] == [
        {
            "filename": "labels.json",
            "reason": "1 entry skipped (no geometry: 1)",
            "skipped": 1,
            "total": 1,
        }
    ]
    warnings = [r.getMessage() for r in caplog.records if r.name == "visiofirm.services.imports.report"]
    assert warnings == ["labels.json: skipped 1 of 1 annotations (no geometry: 1)"]


def test_creating_a_project_reports_unrecognised_annotation_files(client: TestClient) -> None:
    upload_id = _upload(
        client,
        [("street.png", _png(21)), ("broken.json", b"{"), ("data.yaml", b"path: .\n")],
    )
    response = client.post(
        "/projects",
        json={
            "name": "BrokenAnnotations",
            "setup_type": "Bounding Box",
            "classes": ["car"],
            "upload_id": upload_id,
        },
    )
    assert response.status_code == 201, response.text
    rejected = {item["filename"]: item["reason"] for item in response.json()["rejected"]}
    assert set(rejected) == {"broken.json", "data.yaml"}
    assert "malformed JSON" in rejected["broken.json"]
    assert "no class names" in rejected["data.yaml"]


def test_the_name_cursor_hides_server_paths_and_still_pages(client: TestClient, cache_dir: Path) -> None:
    project = _create(client, "NameCursor", "Bounding Box", [(f"n{i}.png", _png(i)) for i in range(5)])
    walked: list[str] = []
    cursors: list[str] = []
    after: str | None = None
    while True:
        params: dict[str, str | int] = {"order": "name", "limit": 2}
        if after is not None:
            params["after"] = after
        page = client.get(f"/projects/{project}/images/page", params=params).json()
        walked += [i["filename"] for i in page["items"]]
        if not (after := page["next_cursor"]):
            break
        cursors.append(after)
    assert walked == [f"n{i}.png" for i in range(5)]
    assert cursors and all("/" not in c and str(cache_dir) not in c for c in cursors)


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
def test_a_full_disk_or_quota_on_a_chunk_is_storage_full(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    opened = Path.open

    def refuse_chunks(self: Path, mode: str = "r", *args: object, **kwargs: object) -> object:
        if self.name.startswith("chunk-") and "w" in mode:
            raise OSError(code, "no space")
        return opened(self, mode, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", refuse_chunks)
    upload_id = client.post("/uploads").json()["upload_id"]
    response = client.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("a.png", _png(3))},
        data={"file_id": "f", "chunk_index": 0},
    )
    assert response.status_code == 507, response.text


def test_a_same_name_upload_keeps_the_original_image(client: TestClient, cache_dir: Path) -> None:
    project = _create(client, "SameName", "Bounding Box", [("kept.png", _png(4))])
    stored = cache_dir / "projects" / project / "images" / "kept.png"
    original = stored.read_bytes()
    result = client.post(
        f"/projects/{project}/images", files=[("files", ("kept.png", _png(5, (50, 50)), "image/png"))]
    ).json()
    assert (result["added"], result["received"], result["rejected"]) == (0, 1, ["kept.png"])
    assert "already has a file with this name" in result["reasons"][0]["reason"]
    assert stored.read_bytes() == original


def test_loose_files_keep_names_in_any_script(client: TestClient, cache_dir: Path) -> None:
    """werkzeug's ASCII-only rule turned 街景.jpg into "jpg", which no import then accepted."""
    upload_id = client.post("/uploads").json()["upload_id"]
    sent = [
        ("街景.png", _png(6)),
        ("ñandú.png", _png(7)),
        ("../escape.png", _png(8)),
        ("..\\escape.png", _png(8)),
        (".hidden.png", _png(10)),
    ]
    body = client.post(f"/uploads/{upload_id}/batch", files=[("files", f) for f in sent]).json()
    assert [f["filename"] for f in body["stored"]] == ["街景.png", "ñandú.png"]
    assert {r["reason"] for r in body["rejected"]} == {"malformed filename"}
    assert len(body["rejected"]) == 3
    assert not (cache_dir / "uploads" / "escape.png").exists()

    chunked = client.put(
        f"/uploads/{upload_id}/chunks",
        data={"file_id": "u", "chunk_index": 0},
        files={"chunk": ("blob", _png(11))},
    )
    assert chunked.status_code == 200, chunked.text

    def assemble(filename: str) -> dict:
        form = {"file_id": "u", "filename": filename, "total_chunks": 1}
        return client.post(f"/uploads/{upload_id}/files", data=form).json()

    # A multipart file name cannot carry a control character; a form field can.
    assert assemble("bell\x07.png")["detail"] == "Malformed filename"
    assert assemble("公园.png")["filename"] == "公园.png"

    response = client.post(
        "/projects",
        json={"name": "Unicode", "setup_type": "Bounding Box", "classes": ["car"], "upload_id": upload_id},
    )
    assert response.status_code == 201 and response.json()["image_count"] == 3, response.text
    assert client.get("/projects/Unicode/images/街景.png/annotations").status_code == 200

    direct = client.post(
        "/projects/Unicode/images",
        files=[
            ("files", ("añadido.png", _png(12), "image/png")),
            ("files", ("a/b.png", _png(13), "image/png")),
        ],
    ).json()
    assert direct["added"] == 1 and direct["rejected"] == ["a/b.png"]
