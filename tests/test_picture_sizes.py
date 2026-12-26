"""Pictures of unusual size: far longer than wide, or with more pixels than can be read."""

from __future__ import annotations

import io
import logging
import uuid
import zipfile
from pathlib import Path

import platform_fixtures
import pytest
from conftest import ensure_organisation
from fastapi.testclient import TestClient
from PIL import Image

from tests.png_headers import claimed_png
from visiofirm.core.pictures import read_rgb
from visiofirm.errors import ValidationFailed
from visiofirm.projects import VFProjects

client = platform_fixtures.client
TOO_LARGE = "too large: an image can have 178,956,970 pixels at most"
GIANT = claimed_png(20_000, 20_000)


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "teal").save(buffer, format="PNG")
    return buffer.getvalue()


def _staged(client: TestClient, name: str, content: bytes) -> str:
    upload = client.post("/uploads").json()["upload_id"]
    sent = client.post(f"/uploads/{upload}/batch", files=[("files", (name, content))])
    assert sent.status_code == 200, sent.text
    return upload


def _project(client: TestClient, kind: str = "Bounding Box", **more: object) -> dict:
    body = {"name": f"Sizes{uuid.uuid4().hex[:6]}", "setup_type": kind, "classes": ["car"], **more}
    made = client.post("/projects", json=body)
    assert made.status_code == 201, made.text
    return made.json()


# ------------------------------------------------------------------ very thin
@pytest.mark.parametrize(("width", "height"), [(3000, 1), (1, 3000)])
@pytest.mark.parametrize("kind", ["Bounding Box", "Semantic Segmentation"])
def test_a_very_thin_picture_is_drawn(client, width: int, height: int, kind: str) -> None:
    name = _project(client, kind)["name"]
    added = client.post(f"/projects/{name}/images", files=[("files", ("thin.png", _png(width, height)))])
    assert added.json()["added"] == 1
    image = f"/projects/{name}/images/thin.png"
    counts = {"size": [height, width], "counts": [0, width * height]}
    shape = {"mask": counts} if kind.startswith("Semantic") else {"bbox": [0, 0, width, height]}
    saved = client.put(f"{image}/annotations", json={"annotations": [{"label": "car", **shape}]})
    assert saved.status_code == 200, saved.text
    for query in ({}, {"crop": f"0,0,{width},{height}"}):
        drawn = client.get(f"{image}/render", params={"max_side": 1024, **query})
        assert drawn.status_code == 200, drawn.text
        assert sorted(Image.open(io.BytesIO(drawn.content)).size) == [1, 1024]
    assert client.get(f"{image}/thumbnail").status_code == 200


# ------------------------------------------------------------------ too many pixels
def test_a_giant_picture_is_refused_with_the_limit_when_it_is_added(client) -> None:
    name = _project(client)["name"]
    answer = client.post(f"/projects/{name}/images", files=[("files", ("giant.png", GIANT))]).json()
    assert answer["reasons"] == [{"filename": "giant.png", "reason": TOO_LARGE, "taken": False}]
    assert answer["added"] == 0


def test_a_giant_picture_is_refused_with_the_limit_in_an_import(client) -> None:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("set/packed.png", GIANT)
    made = _project(client, upload_id=_staged(client, "giant.png", GIANT))
    assert made["rejected"] == [{"filename": "giant.png", "reason": TOO_LARGE, "taken": False}]
    upload = _staged(client, "bundle.zip", archive.getvalue())
    result = client.post(f"/projects/{made['name']}/imports", json={"upload_id": upload}).json()
    assert [one["reason"] for one in result["rejected"]] == [TOO_LARGE]


@pytest.mark.parametrize("packed", [False, True], ids=["folder", "archive"])
def test_a_giant_picture_is_named_with_the_limit_from_a_path(tmp_path: Path, caplog, packed: bool) -> None:
    ensure_organisation()
    source = tmp_path / "pictures"
    source.mkdir()
    (source / "small.png").write_bytes(_png(20, 10))
    (source / "giant.png").write_bytes(GIANT)
    if packed:
        archive = tmp_path / "pictures.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for path in source.iterdir():
                bundle.write(path, path.name)
        source = archive
    with caplog.at_level(logging.WARNING):
        name, root = f"Path-{uuid.uuid4().hex[:6]}", str(tmp_path / "projects")
        VFProjects.new_project(["car"], str(source), "Bounding Box", name, projects_folder=root)
    assert TOO_LARGE in caplog.text and "giant.png" in caplog.text


def test_a_giant_picture_that_is_there_already_says_so(tmp_path: Path) -> None:
    (tmp_path / "giant.png").write_bytes(GIANT)
    with pytest.raises(ValidationFailed, match="This picture is too large: .* 178,956,970"):
        read_rgb(tmp_path / "giant.png")
