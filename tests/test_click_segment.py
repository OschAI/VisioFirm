"""One-click segmentation on the server: what it answers, and when its model is in memory."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from visiofirm.inference import registry
from visiofirm.services.click_segment import ClickSegmenter, choose
from visiofirm.services.outlines import mask_to_polygon


class FakeModel:
    """Three nested masks for any click, like SAM: a part, a bigger part, the whole."""

    name = "fake"

    def __init__(self) -> None:
        self.encoded = 0
        self.closed = False

    def segment(self, image: Image.Image, boxes: object) -> np.ndarray:
        raise NotImplementedError

    def encode(self, image: Image.Image) -> tuple[int, int]:
        self.encoded += 1
        return image.size

    def prompt(
        self,
        encoded: object,
        points: object = (),
        labels: object = (),
        box: object = None,
        *,
        multimask: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        assert isinstance(encoded, tuple)
        width, height = encoded
        masks = np.zeros((3, height, width), dtype=bool)
        masks[0, 40:50, 40:50] = True  # the jacket
        masks[1, 30:60, 35:55] = True  # the torso
        masks[2, 10:90, 30:60] = True  # the person
        return masks, np.array([0.95, 0.90, 0.88], dtype=np.float32)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "scene.png"
    Image.new("RGB", (100, 100), (120, 120, 120)).save(path)
    return str(path)


def test_a_click_loads_the_model_once_and_encodes_each_image_once(picture) -> None:
    models: list[FakeModel] = []

    def loader() -> FakeModel:
        models.append(FakeModel())
        return models[-1]

    session = ClickSegmenter(loader=loader)

    session.click(picture, "tab-aaaaaaaa", [(45, 45)], [1])
    found = session.click(picture, "tab-aaaaaaaa", [(50, 50)], [1])

    assert len(models) == 1 and models[0].encoded == 1
    assert session.loaded and found.backend == "fake"


def test_the_last_editor_closing_unloads_the_model(picture) -> None:
    model = FakeModel()
    session = ClickSegmenter(loader=lambda: model)
    session.click(picture, "tab-aaaaaaaa", [(45, 45)], [1])
    session.heartbeat("tab-bbbbbbbb")

    session.release("tab-aaaaaaaa")
    assert session.loaded, "another editor is still open"
    session.release("tab-bbbbbbbb")
    assert not session.loaded and model.closed


def test_an_editor_that_stops_calling_in_lets_the_model_go(picture, monkeypatch) -> None:
    # A frozen clock, as Windows' ~15 ms tick gives: the click and the reap read the same time.
    monkeypatch.setattr("visiofirm.services.click_segment.time.monotonic", lambda: 1000.0)
    model = FakeModel()
    session = ClickSegmenter(loader=lambda: model, stale_after=0.0)
    session.click(picture, "tab-aaaaaaaa", [(45, 45)], [1])

    session.reap()

    assert not session.loaded and model.closed


def test_shutting_down_unloads_the_model(picture) -> None:
    model = FakeModel()
    session = ClickSegmenter(loader=lambda: model)
    session.prepare(picture, "tab-aaaaaaaa")

    session.shutdown()

    assert not session.loaded and model.closed


def test_the_best_scored_mask_unless_the_whole_object_is_wanted() -> None:
    masks, scores = FakeModel().prompt((100, 100), [(45, 45)], [1])

    assert masks[choose(masks, scores)].sum() == 100  # the jacket
    assert masks[choose(masks, scores, whole_object=True)].sum() == 80 * 30  # the person


def test_a_mask_becomes_an_outline() -> None:
    mask = np.zeros((100, 100), dtype=bool)
    mask[20:40, 10:60] = True

    polygon = mask_to_polygon(mask)

    assert polygon is not None
    box = polygon.bbox  # through the edge pixels' centres
    assert (box.x, box.y, box.width, box.height) == (10.0, 20.0, 49.0, 19.0)


def test_auto_prefers_sam2_and_falls_back_to_efficientsam3(monkeypatch) -> None:
    spec_type = type(registry._BY_NAME["sam2"])
    monkeypatch.setattr(spec_type, "is_available", property(lambda spec: True))
    assert registry.resolve("auto") == "sam2"
    assert registry.resolve("efficientsam3") == "efficientsam3"

    monkeypatch.setattr(spec_type, "is_available", property(lambda spec: spec.name != "sam2"))
    assert registry.resolve("auto") == "efficientsam3"

    monkeypatch.setattr(spec_type, "is_available", property(lambda spec: False))
    assert registry.resolve("auto") == "sam2", "the one to install"


def test_without_its_packages_one_click_says_what_installs_them(client_and_project, monkeypatch) -> None:
    from visiofirm.services.click_segment import SEGMENTER

    client, project, _ = client_and_project
    monkeypatch.setattr(SEGMENTER, "_model", None)
    monkeypatch.setattr(type(registry._BY_NAME["sam2"]), "missing", property(lambda spec: ["torch"]))
    image = f"/api/v1/projects/{project}/images/scene.png/segment"
    for answer in (
        client.post(f"{image}/prepare", json={}),
        client.post(image, json={"points": [[50, 50]], "labels": [1]}),
    ):
        told = answer.json()
        assert (answer.status_code, told["error"]) == (501, "not_installed")
        assert "pip install 'visiofirm[inference]'" in told["detail"]
        assert "incident" not in told, "nothing is wrong with the server"


def test_models_that_cannot_run_are_not_listed(monkeypatch) -> None:
    from visiofirm.inference import weights
    from visiofirm.services import server_info

    monkeypatch.setattr(server_info.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(weights, "known_models", frozenset)  # those of an installed Ultralytics
    listed = server_info.models()
    assert listed.open_vocabulary == [] and not any(listed.detectors.values())


@pytest.fixture(scope="module")
def client_and_project(cache_dir):
    """An authenticated client and a 3D project holding one 100x100 image."""
    import hashlib
    import io

    from fastapi.testclient import TestClient

    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Click", "Tester", "clicker", "clicker@click.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("clicker").id)
    with TestClient(visiofirm.create_app(), headers={"Authorization": f"Bearer {key}"}) as client:
        buffer = io.BytesIO()
        Image.new("RGB", (100, 100), (90, 90, 90)).save(buffer, format="PNG")
        data = buffer.getvalue()
        upload = client.post("/api/v1/uploads").json()["upload_id"]
        client.put(
            f"/api/v1/uploads/{upload}/chunks",
            files={"chunk": ("scene.png", data)},
            data={"file_id": "f0", "chunk_index": 0},
        )
        client.post(
            f"/api/v1/uploads/{upload}/files",
            data={
                "file_id": "f0",
                "filename": "scene.png",
                "total_chunks": 1,
                "checksum": hashlib.md5(data).hexdigest(),
            },
        )
        created = client.post(
            "/api/v1/projects",
            json={
                "name": "ClickYard",
                "description": "d",
                "setup_type": "3D Bounding Box",
                "classes": ["person"],
                "upload_id": upload,
            },
        )
        assert created.status_code == 201, created.text
        filename = client.get("/api/v1/projects/ClickYard/images").json()[0]["filename"]
        yield client, "ClickYard", filename


def test_the_endpoint_returns_an_outline_and_a_3d_box(monkeypatch, client_and_project) -> None:
    """Through HTTP, with the model faked and the depth map faked."""
    import visiofirm.api.v1.segment as route
    from visiofirm.domain import Box3D

    client, project, filename = client_and_project
    monkeypatch.setattr(route, "SEGMENTER", ClickSegmenter(loader=FakeModel))
    seen = {}

    def fake_lift(repo, path, mask, *, model=None, device=None):
        seen["area"] = int(mask.sum())
        return Box3D(cx=0.0, cy=0.0, cz=5.0, length=1.0, width=0.5, height=1.8, yaw=0.0)

    monkeypatch.setattr(route, "lift_object", fake_lift)

    response = client.post(
        f"/api/v1/projects/{project}/images/{filename}/segment",
        json={"client": "tab-aaaaaaaa", "points": [[45, 45]], "labels": [1], "box3d": True},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["backend"] == "fake"
    assert seen["area"] == 80 * 30, "a 3D box is fitted to the whole object"
    assert body["box3d"]["height"] == 1.8
    assert (body["x"], body["y"], body["width"], body["height"]) == (30, 10, 30, 80)
