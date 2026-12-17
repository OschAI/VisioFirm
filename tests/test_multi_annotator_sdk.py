"""The SDK for several annotators per image: passes, the comparison and comments, over HTTP."""

from __future__ import annotations

import socket
import threading
import time

import httpx
import numpy as np
import pytest
from PIL import Image

pytestmark = pytest.mark.slow

BOX = {"bbox": [4, 4, 20, 20]}


@pytest.fixture(scope="module")
def server(cache_dir):
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    keys = {}
    for name in ("sdklead", "sdkmate"):
        create_user(name.title(), "Sdk", name, f"{name}@sdk.test", "pw-long-enough", "acme")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield url, keys
    live.should_exit = True
    thread.join(timeout=10)


def test_two_people_annotate_compare_and_talk(server, tmp_path) -> None:
    from visiofirm import Client

    url, keys = server
    lead, mate = Client(url, api_key=keys["sdklead"]), Client(url, api_key=keys["sdkmate"])
    org = lead.request("POST", "/orgs", json={"name": "Sdk Lab"})["slug"]
    lead.request("PUT", f"/orgs/{org}/members", json={"username": "sdkmate", "role": "editor"})
    project = lead.create_project("SdkPairs", setup_type="Bounding Box", classes=["car", "dog"], org=org)
    picture = tmp_path / "pic.png"
    Image.fromarray(np.zeros((40, 40, 3), np.uint8)).save(picture)
    project.upload(picture)
    theirs = mate.project(project.name)

    for client_project, label in ((project, "car"), (theirs, "dog")):
        made = client_project.start_annotation_set("pic.png")
        client_project.save_annotation_set(made.id, [{"label": label, **BOX}], submit=True)
    assert [s.status for s in project.annotation_sets("pic.png").sets] == ["submitted", "submitted"]
    result = project.compare("pic.png")
    assert (result.agreement, result.objects[0].state) == (0.0, "conflict")

    note = theirs.comment("pic.png", "car or dog? @sdklead")
    assert [c.id for c in project.comments(mentions_me=True)] == [note.id]
    assert project.resolve_comment(note.id).resolved is True
    assert project.comments(unresolved=True) == []
