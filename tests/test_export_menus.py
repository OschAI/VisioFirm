"""The formats that the menus of the two editors offer are those the exporter writes for the project."""

from __future__ import annotations

import io
import json
import re
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient

import visiofirm
from visiofirm import annotypes
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.annotypes import TaskExporter
from visiofirm.annotypes.builtin import BoxType
from visiofirm.domain import SetupType
from visiofirm.services.scenes import support

OWN = ["VISIOFIRM_JSONL"] + ["VISIOFIRM_PARQUET"] * (find_spec("pyarrow") is not None)
EVENTS = {"key": "happenings", "type": "event", "name": "Happenings", "classes": ["stop"]}


@pytest.fixture(scope="module")
def client():
    init_db()
    create_user("Menu", "User", "menuuser", "menus@test.local", "pw", "acme")
    with TestClient(visiofirm.create_app()) as made:
        key = generate_api_key(get_user_by_username("menuuser").id)
        made.headers["Authorization"] = f"Bearer {key}"
        login = {"identifier": "menuuser", "password": "pw"}
        token = made.post("/auth/login", data=login, follow_redirects=False).cookies["access_token"]
        made.cookies.set("access_token", token)
        yield made


def _page(client: TestClient, name: str, setup_type: str, *tasks: dict[str, object]) -> str:
    body = {"name": name, "setup_type": setup_type, "classes": ["car"]}
    made = client.post("/api/v1/projects", json=body)
    assert made.status_code == 201, made.text
    folder = made.json()["name"]
    for task in tasks:
        added = client.post(f"/api/v1/projects/{folder}/tasks", json=task)
        assert added.status_code == 201, added.text
    page = client.get(f"/annotation/{folder}")
    assert page.status_code == 200
    return page.text


def _config(page: str) -> dict[str, object]:
    return json.loads(re.search(r'<script id="app-config"[^>]*>(.*?)</script>', page, re.S).group(1))


@pytest.mark.parametrize(
    ("setup_type", "formats"),
    [
        ("Bounding Box", "COCO CSV CVAT_XML LABEL_STUDIO LABELME MASK PASCAL_VOC YOLO"),
        ("Oriented Bounding Box", "CSV DOTA LABEL_STUDIO YOLO"),
        ("Classification", "CSV LABEL_STUDIO"),
    ],
)
def test_the_bulk_menu_offers_what_the_project_exports_to(client, setup_type: str, formats: str) -> None:
    page = _page(client, f"Bulk {setup_type}", setup_type)
    assert _config(page)["exportFormats"] == [*formats.split(), *OWN]


@pytest.mark.parametrize(
    ("setup_type", "formats"),
    [
        ("Video Detection", "COCO_SEG_VIDEO COCO_VIDEO CVAT_XML MOT"),
        ("Video Segmentation", "COCO_SEG_VIDEO COCO_VIDEO CVAT_XML MASK_SEQUENCE MASK_VIDEO"),
        ("Video Keypoints", "COCO_VIDEO CVAT_XML"),
    ],
)
def test_the_video_menu_offers_what_the_project_exports_to(client, setup_type: str, formats: str) -> None:
    page = _page(client, f"Menu {setup_type}", setup_type)
    offered = re.findall(r'class="format-option" data-value="(\w+)"', page)
    assert offered == [*formats.split(), "VISIOFIRM_JSONL"]


def test_the_video_menu_offers_a_plugins_format(client, monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = BoxType()
    plugin.exporters = {"COUNT": TaskExporter(frozenset({"video"}), lambda _job: io.BytesIO())}
    monkeypatch.setitem(annotypes._types, "box", plugin)
    page = _page(client, "Menu Video Plugin", "Video Detection")
    offered = re.findall(r'class="format-option" data-value="(\w+)"', page)
    assert offered == ["COUNT", "VISIOFIRM_JSONL"]


def _cards(page: str) -> list[str]:
    return re.findall(r'class="format-card" data-format="(\w+)"', page)


@pytest.mark.parametrize("kind", [kind for kind in SetupType if kind.preset_type and kind.media != "video"])
def test_the_export_dialog_has_a_card_for_every_format(client, kind: SetupType) -> None:
    if kind.media == "scene" and support.missing_modules():
        pytest.skip("the scenes extra is not installed")
    page = _page(client, f"Cards {kind}", kind)
    assert sorted(_cards(page)) == sorted(_config(page)["exportFormats"])


def test_the_export_dialog_offers_a_plugins_format(client, monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = BoxType()
    writer = TaskExporter(frozenset({"image"}), lambda _job: io.BytesIO())
    plugin.exporters = {"COUNT": writer, "COCO": writer}
    monkeypatch.setitem(annotypes._types, "box", plugin)
    page = _page(client, "Menu Plugin", "Bounding Box")
    assert _cards(page) == ["COCO", "COUNT", *OWN]
    assert _config(page)["exportFormats"] == ["COCO", "COUNT", *OWN]


def test_tasks_without_a_format_in_common_have_visiofirms_own(client) -> None:
    page = _page(client, "Menu Events", "Video Detection", EVENTS)
    assert re.findall(r'class="format-option" data-value="(\w+)"', page) == ["VISIOFIRM_JSONL"]
