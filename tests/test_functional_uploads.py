"""The upload endpoints the front end calls: single files, batches and what is refused."""

from __future__ import annotations

import io

import functional_fixtures
import pytest
from functional_fixtures import _png

server = functional_fixtures.server
api = functional_fixtures.api
pages = functional_fixtures.pages
project = functional_fixtures.project

pytestmark = pytest.mark.slow


# ------------------------------------------------------------------- uploads
def test_upload_rejects_a_corrupted_file(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    api.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("x.png", b"abc")},
        data={"file_id": "g", "chunk_index": 0},
    )
    response = api.post(
        f"/uploads/{upload_id}/files",
        data={"file_id": "g", "filename": "x.png", "total_chunks": 1, "checksum": "deadbeef"},
    )
    assert response.status_code == 400


def test_upload_reports_which_chunks_are_missing(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    api.put(
        f"/uploads/{upload_id}/chunks",
        files={"chunk": ("x.png", b"abc")},
        data={"file_id": "g", "chunk_index": 0},
    )
    response = api.post(
        f"/uploads/{upload_id}/files", data={"file_id": "g", "filename": "x.png", "total_chunks": 4}
    )
    assert response.status_code == 400
    assert response.json()["context"]["missing_chunks"] == [1, 2, 3]


def test_upload_id_cannot_escape_its_directory(api):
    assert api.get("/uploads/..%2F..%2Fetc").status_code in (400, 404)


def _batch(api, upload_id: str, files: list[tuple[str, bytes]]) -> dict:
    response = api.post(f"/uploads/{upload_id}/batch", files=[("files", f) for f in files])
    assert response.status_code == 200, response.text
    return response.json()


def test_batch_upload_stores_good_files_and_explains_the_rest(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    body = _batch(
        api,
        upload_id,
        [("a.png", _png(1)), ("labels.json", b"{}"), ("notes.exe", b"MZ"), ("..", b"x")],
    )
    assert [f["filename"] for f in body["stored"]] == ["a.png", "labels.json"]
    assert {r["filename"]: r["reason"] for r in body["rejected"]} == {
        "notes.exe": "unsupported file type",
        "..": "unsupported file type",
    }
    assert api.get(f"/uploads/{upload_id}").json()["files"] == {"a.png": len(_png(1)), "labels.json": 2}


def test_batch_upload_refuses_an_oversized_batch(api):
    upload_id = api.post("/uploads").json()["upload_id"]
    response = api.post(
        f"/uploads/{upload_id}/batch", files=[("files", (f"{i}.png", b"x")) for i in range(201)]
    )
    assert response.status_code == 400


def test_hundreds_of_images_import_in_batches(api):
    """The browser's path for a large folder: many small batches, then one import."""
    upload_id = api.post("/uploads").json()["upload_id"]
    images = [(f"many{i:03d}.png", _png(i, (24, 32))) for i in range(300)]
    for start in range(0, len(images), 50):
        assert not _batch(api, upload_id, images[start : start + 50])["rejected"]
    response = api.post(
        "/projects",
        json={"name": "Many", "setup_type": "Bounding Box", "classes": ["car"], "upload_id": upload_id},
    )
    assert response.status_code == 201, response.text
    assert response.json()["image_count"] == 300
    assert response.json()["rejected"] == []


def test_import_reports_files_it_could_not_use(api):
    import zipfile

    project = api.post(
        "/projects", json={"name": "Rejects", "setup_type": "Bounding Box", "classes": ["car"]}
    ).json()["name"]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("set/zipped.png", _png(7))
        bundle.writestr("../escape.png", _png(8))
    upload_id = api.post("/uploads").json()["upload_id"]
    sent = [("broken.png", b"not an image"), ("clip.mp4", b"\x00"), ("bundle.zip", archive.getvalue())]
    _batch(api, upload_id, sent)
    result = api.post(f"/projects/{project}/imports", json={"upload_id": upload_id}).json()
    assert result["new_images"] == 1
    assert {r["filename"]: r["reason"] for r in result["rejected"]} == {
        "bundle.zip: ../escape.png": "not a path inside the archive",
        "broken.png": "not a readable image",
        "clip.mp4": "not a supported image format",
    }
    names = [i["filename"] for i in api.get(f"/projects/{project}/images").json()]
    assert "zipped.png" in names and "escape.png" not in names
