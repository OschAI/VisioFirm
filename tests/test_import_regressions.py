"""Regressions in importing, paging and uploading that colleagues reproduced.

In-process (TestClient), so it runs in the fast suite.
"""

from __future__ import annotations

import errno
import io
import json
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
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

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


def test_the_preview_passes_over_a_coco_caption_file(client: TestClient) -> None:
    captions = {
        "images": [{"id": 1, "file_name": "street.png"}],
        "annotations": [{"id": 1, "image_id": 1, "caption": "A car in a street."}],
    }
    upload_id = client.post("/uploads").json()["upload_id"]
    file = ("files", ("captions.json", json.dumps(captions).encode()))
    client.post(f"/uploads/{upload_id}/batch", files=[file])
    preview = client.get(f"/uploads/{upload_id}/annotations", params={"classes": "car,person"})
    assert preview.status_code == 200, preview.text
    assert preview.json()["class_mapping"] == {"unknown": None}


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
    assert result == {"added": 0, "received": 1, "rejected": ["kept.png"]}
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
