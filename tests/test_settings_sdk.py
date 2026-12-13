"""Preferences and project settings from the Python SDK and the command line, against a real server."""

from __future__ import annotations

import io
import json
import socket
import threading
import time

import httpx
import pytest


@pytest.fixture(scope="module")
def server():
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("sdkowner", "sdkfriend"):
        create_user("Sdk", "User", name, f"{name}@test.local", "pw", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "keys": keys}
    srv.should_exit = True
    thread.join(timeout=10)


def test_sdk_preferences(server):
    from visiofirm import Client
    from visiofirm.errors import ValidationFailed

    vf = Client(server["url"], api_key=server["keys"]["sdkowner"])
    assert vf.preferences()["show_labels"] is False
    changed = vf.set_preferences(show_labels=True, prediction_outline="dotted")
    assert changed["show_labels"] is True and changed["prediction_outline"] == "dotted"
    assert vf.preferences() == changed
    with pytest.raises(ValidationFailed):
        vf.set_preferences(annotation_thickness=100)
    assert vf.reset_preferences()["show_labels"] is False


def test_sdk_project_settings_and_lifecycle(server):
    from visiofirm import Client
    from visiofirm.errors import Conflict, NotFound

    vf = Client(server["url"], api_key=server["keys"]["sdkowner"])
    project = vf.create_project("SdkSettings", setup_type="Bounding Box", classes=["cat", "dog"])
    assert project.settings()["classes"] == ["cat", "dog"]
    updated = project.update_settings(
        name="Pets",
        labeling_guide="cat: felines",
        preannotation={"box_threshold": 0.4, "review_threshold": 0.5},
    )
    assert updated["name"] == "Pets" and updated["preannotation"]["box_threshold"] == 0.4
    assert project.reorder_classes(["dog", "cat"]) == ["dog", "cat"]

    assert project.set_visibility("private")["visibility"] == "private"
    assert project.archive()["archived"] is True
    with pytest.raises(Conflict):
        project.add_classes(["bird"])
    assert project.unarchive()["archived"] is False
    project.add_classes(["bird"])

    moved = project.transfer(user="sdkfriend")
    assert moved["org_name"].startswith("sdkfriend")
    with pytest.raises(NotFound):
        project.settings()
    friend = Client(server["url"], api_key=server["keys"]["sdkfriend"]).project("SdkSettings")
    friend.delete()
    with pytest.raises(NotFound):
        friend.settings()


@pytest.fixture
def cli(server, tmp_path, monkeypatch):
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(tmp_path / "creds.json"))
    monkeypatch.setenv("VISIOFIRM_TOKEN", server["keys"]["sdkowner"])
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    (tmp_path / "creds.json").write_text(json.dumps({"default": server["url"], "servers": {}}))
    return main


def test_cli_preferences(cli, capsys):
    assert cli(["prefs", "set", "crosshair=true", "label_font_size=18", "prediction_outline=solid"]) == 0
    shown = capsys.readouterr().out
    assert "crosshair" in shown and "18" in shown and '"solid"' in shown
    assert cli(["prefs"]) == 0 and "18" in capsys.readouterr().out
    assert cli(["prefs", "set", "label_font_size=200"]) == 1
    assert cli(["prefs", "set", "nonsense"]) == 1
    assert cli(["prefs", "reset"]) == 0 and "12" in capsys.readouterr().out


def test_cli_archives_a_project_locally(server, capsys):
    from visiofirm import Client
    from visiofirm.cli import main
    from visiofirm.db.accounts import get_account_store

    Client(server["url"], api_key=server["keys"]["sdkowner"]).create_project(
        "CliArchive", setup_type="Bounding Box", classes=["a"]
    )
    assert main(["projects", "archive", "CliArchive"]) == 0
    assert get_account_store().project_record("CliArchive").archived
    assert main(["projects", "show", "CliArchive"]) == 0 and "yes" in capsys.readouterr().out
    assert main(["projects", "unarchive", "CliArchive"]) == 0
    assert not get_account_store().project_record("CliArchive").archived
    assert main(["projects", "archive", "NoSuchProject"]) == 1


def test_sdk_discard_with_an_empty_filter_discards_nothing(server, tmp_path):
    from PIL import Image

    from visiofirm import Client

    vf = Client(server["url"], api_key=server["keys"]["sdkowner"])
    project = vf.create_project("SdkDiscard", setup_type="Bounding Box", classes=["cat"])
    Image.new("RGB", (40, 30), "white").save(tmp_path / "one.png")
    project.upload(tmp_path / "one.png")
    box = {"label": "cat", "bbox": [2, 2, 10, 10], "confidence": 0.6}
    vf.request("PUT", "/projects/SdkDiscard/images/one.png/predictions", json={"predictions": [box]})
    assert project.discard_predictions(images=[])["deleted"] == 0
    assert project.discard_predictions(classes=[])["deleted"] == 0
    assert len(project.annotations("one.png")["predictions"]) == 1
    assert project.discard_predictions()["deleted"] == 1


def test_sdk_delete_annotations_keeps_the_1_4_keywords(server, tmp_path):
    from PIL import Image

    from visiofirm import Client

    vf = Client(server["url"], api_key=server["keys"]["sdkowner"])
    project = vf.create_project("SdkLegacyDelete", setup_type="Bounding Box", classes=["cat"])
    Image.new("RGB", (40, 30), "white").save(tmp_path / "two.png")
    project.upload(tmp_path / "two.png")
    box = {"label": "cat", "bbox": [2, 2, 10, 10], "confidence": 0.6}
    vf.request("PUT", "/projects/SdkLegacyDelete/images/two.png/predictions", json={"predictions": [box]})
    assert project.delete_annotations(image="two.png", predictions=True)["deleted"] == 1
    assert not project.annotations("two.png")["predictions"]
