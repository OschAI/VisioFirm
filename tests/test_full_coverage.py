"""Everything the web UI does, from the SDK, the REST API and the assistant's tools.

One real server over HTTP: the SDK drives it, and the tools are called the way
an MCP client calls them (``POST /agent/tools/{name}``). The model-backed tools
(detector, click segmenter, depth) run with their models stubbed, so this
checks the plumbing in the fast suite; the recordings run them for real.
Last, the in-app chat with a scripted model: a project made from files attached
to a message, classes added and removed, the layout changed, the balance asked
about, and the project deleted, each destructive step through an approval.
"""

from __future__ import annotations

import io
import json
import socket
import threading
import time
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest
from fake_llm import FakeLLM
from PIL import Image

cv2 = pytest.importorskip("cv2")

# Run here; tests/test_platform_api.py checks every other tool.
COVERAGE_TOOLS = {
    "class_balance",
    "create_project",
    "import_upload",
    "delete_images",
    "classify_images",
    "estimate_depth",
    "lift_box3d",
    "view_frame",
    "detect_frame",
    "segment_frame",
    "set_class_style",
    "export_dataset",
    "list_jobs",
    "cancel_job",
    "delete_tag",
    "resolve_flag",
}


def _png(seed: int, size: tuple[int, int] = (120, 160)) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (*size, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


def _clip(path: Path, frames: int = 12) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for n in range(frames):
        image = np.full((120, 160, 3), 120, dtype=np.uint8)
        image[40:70, 10 + 5 * n : 40 + 5 * n] = (40, 40, 220)
        writer.write(image)
    writer.release()


@pytest.fixture(scope="module")
def server():
    import uvicorn

    import visiofirm
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Cover", "Age", "coveruser", "cover@test.local", "pw", "acme")
    user_id = get_user_by_username("coveruser").id
    before = admins()
    set_admins([*before, user_id])  # the fake model is on localhost, which only admins may add
    key = generate_api_key(user_id)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = visiofirm.create_app()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"url": url, "key": key, "app": app, "user_id": user_id}
    srv.should_exit = True
    thread.join(timeout=10)
    set_admins(before)


@pytest.fixture(scope="module")
def vf(server):
    from visiofirm import Client

    return Client(server["url"], api_key=server["key"])


@pytest.fixture(scope="module")
def api(server):
    with httpx.Client(
        base_url=f"{server['url']}/api/v1", headers={"Authorization": f"Bearer {server['key']}"}, timeout=60
    ) as client:
        yield client


def tool(vf, tool_name: str, /, **arguments) -> dict:
    out = vf.call_tool(tool_name, **arguments)
    assert not out["isError"], (tool_name, out["content"][0]["text"])
    return out["structuredContent"]


def _box(label: str, x: float, y: float, w: float = 40, h: float = 30) -> dict:
    return {"label": label, "bbox": [x, y, w, h]}


# ------------------------------------------------------------------ the SDK
def test_sdk_project_from_a_folder_and_a_zip(vf, tmp_path):
    folder = tmp_path / "shots"
    folder.mkdir()
    for i in range(3):
        (folder / f"f{i}.png").write_bytes(_png(i))
    archive = tmp_path / "more.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("nested/z0.png", _png(10))
    project = vf.create_project(
        "SdkCover", setup_type="Bounding Box", classes=["car", "van"], files=[folder, archive]
    )
    assert {i.filename for i in project.images()} == {"f0.png", "f1.png", "f2.png", "z0.png"}
    big = tmp_path / "big.png"
    big.write_bytes(_png(5, size=(1800, 1800)))  # over one chunk: goes in pieces
    assert big.stat().st_size > 8 * 1024 * 1024
    assert project.import_files([big]).new_images == 1


def test_sdk_classes_guide_annotations_and_versions(vf):
    project = vf.project("SdkCover")
    project.save_annotations("f0.png", [_box("car", 5, 5), _box("car", 60, 60), _box("van", 10, 80)])
    project.save_annotations("f1.png", [_box("car", 5, 5, 10, 10)])
    balance = project.class_balance()
    rows = {r.label: r for r in balance.classes}
    assert rows["car"].instances == 3 and rows["car"].images == 2 and rows["van"].instances == 1
    assert rows["car"].sizes.model_dump() == {"small": 1, "medium": 2, "large": 0}
    assert balance.imbalance_ratio == 3.0 and balance.unlabelled_images == 3
    assert rows["van"].under_represented and not rows["car"].under_represented
    assert any("Label more 'van'" in s for s in balance.suggestions)

    assert project.rename_class("van", "lorry", dry_run=True).changed == 1
    project.rename_class("van", "lorry")
    project.add_classes(["bus"])
    project.merge_classes(["bus"], "car")
    assert "lorry" in project.classes() and "bus" not in project.classes()
    assert project.delete_class("lorry", delete_annotations=True, dry_run=True).changed == 1
    project.set_guide("car: anything with four wheels")
    assert project.guide().startswith("car")

    saved = project.save_predictions("f2.png", [{**_box("car", 1, 1), "confidence": 0.7}])
    assert saved.saved == 1
    prediction = project.annotations("f2.png").predictions[0]
    moved = project.update_annotation(prediction.id, bbox=[2, 2, 30, 30])
    assert moved.bbox[0] == 2
    project.delete_annotation(prediction.id)
    assert project.render("f0.png")[:2] == b"\xff\xd8"

    flag = project.flag("f1.png", "is this a car?")
    assert project.flags()[0].id == flag.id
    project.resolve_flag(flag.id, "yes")
    assert project.flags() == [] and project.flags(include_resolved=True)

    first = project.commit("first labels")
    project.tag("v1", first.sha)
    assert any(r.name == "v1" for r in project.refs())
    assert project.log()[0].sha == first.sha
    assert project.version_status().head == first.sha
    assert "images" in project.diff("@empty", "v1").model_dump_json()
    project.delete_tag("v1")
    assert not any(r.name == "v1" for r in project.refs())

    assert project.delete_images(["z0.png"], dry_run=True).would_delete == 1
    assert project.delete_images(["z0.png"]).deleted == 1


def test_sdk_tool_catalogue(vf):
    listed = {t["name"]: t for t in vf.tools()}
    assert COVERAGE_TOOLS <= set(listed)
    for name in ("delete_images", "delete_tag", "delete_class", "delete_project"):
        assert listed[name]["destructive"], name
    assert (
        "box3d"
        in listed["write_predictions"]["input_schema"]["properties"]["predictions"]["items"]["properties"]
    )


def test_balance_cli(vf, server, capsys, monkeypatch):
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_TOKEN", server["key"])
    assert main(["balance", "--server", server["url"], "--project", "SdkCover"]) == 0
    printed = capsys.readouterr().out
    assert "car" in printed and "S/M/L" in printed


def test_tasks_cli(vf, server, capsys, monkeypatch):
    from visiofirm.cli import main

    monkeypatch.setenv("VISIOFIRM_TOKEN", server["key"])
    assert main(["tasks", "--server", server["url"], "--project", "SdkCover"]) == 0
    assert "box" in capsys.readouterr().out
    assert main(["tasks", "--server", server["url"], "--project", "SdkCover", "--json"]) == 0
    assert [t["type"] for t in json.loads(capsys.readouterr().out)] == ["box"]


# ------------------------------------------------------------------ the tools
def test_project_tools(vf, api, server, tmp_path):
    upload = vf.upload([_write(tmp_path / "a.png", _png(20)), _write(tmp_path / "b.png", _png(21))])
    made = tool(
        vf,
        "create_project",
        name="ToolCover",
        setup_type="Bounding Box",
        classes=["cat"],
        upload_id=upload.upload_id,
    )
    assert made["image_count"] == 2
    more = vf.upload([_write(tmp_path / "c.png", _png(22))])
    assert tool(vf, "import_upload", project="ToolCover", upload_id=more.upload_id)["new_images"] == 1

    vf.project("ToolCover").save_annotations("a.png", [_box("cat", 3, 3)])
    assert tool(vf, "class_balance", project="ToolCover")["classes"][0]["instances"] == 1

    dry = tool(vf, "delete_images", project="ToolCover", images=["a.png", "nope.png"])
    assert dry["dry_run"] and dry["would_delete_images"] == 1 and dry["by_class"] == {"cat": 1}
    assert tool(vf, "delete_images", project="ToolCover", images=["a.png"], confirm=True)["deleted"] == 1

    styled = tool(
        vf,
        "set_class_style",
        project="ToolCover",
        **{"class": "cat"},
        stroke_color="#ff0000",
        fill_opacity=0.4,
    )
    assert styled["style"] == {"stroke_color": "#ff0000", "fill_opacity": 0.4}
    tool(vf, "set_class_style", project="ToolCover", **{"class": "cat"}, render_mode="fill")
    layout = vf.project("ToolCover").settings().annotation_style
    kept = layout.classes["cat"].model_dump(exclude_none=True)
    assert kept == {"stroke_color": "#ff0000", "fill_opacity": 0.4, "render_mode": "fill"}
    tool(vf, "set_class_style", project="ToolCover", stroke_width=3)
    assert vf.project("ToolCover").settings().annotation_style.defaults.stroke_width == 3

    vf.project("ToolCover").save_annotations("b.png", [_box("cat", 3, 3)])
    # An outline is drawn too (it used to crash the render).
    vf.project("ToolCover").save_predictions(
        "c.png", [{"label": "cat", "segmentation": [[5, 5, 60, 8, 30, 50]]}]
    )
    assert vf.project("ToolCover").render("c.png").startswith(b"\xff\xd8")
    # What the model looks at is drawn in the colour just set: the box's bottom edge is red.
    drawn = np.asarray(Image.open(io.BytesIO(vf.project("ToolCover").render("b.png", overlay="annotations"))))
    r, g, b = np.median(drawn[33, 10:40], axis=0)
    assert r > 180 and g < 90 and b < 90, (r, g, b)
    exported = tool(vf, "export_dataset", project="ToolCover", format="COCO")
    archive = api.get(exported["download_url"].removeprefix("/api/v1"))
    assert archive.status_code == 200 and zipfile.ZipFile(io.BytesIO(archive.content)).namelist()
    again = tool(vf, "export_dataset", project="ToolCover", format="YOLO")
    assert api.get(exported["download_url"].removeprefix("/api/v1")).status_code == 200  # still there
    assert api.get(again["download_url"].removeprefix("/api/v1")).status_code == 200

    vf.project("ToolCover").commit("one")
    vf.project("ToolCover").tag("t1")
    assert tool(vf, "delete_tag", project="ToolCover", name="t1")["would_delete_tag"]["name"] == "t1"
    tool(vf, "delete_tag", project="ToolCover", name="t1", confirm=True)
    flag = vf.project("ToolCover").flag("b.png", "check")
    assert tool(vf, "resolve_flag", project="ToolCover", flag_id=flag.id)["resolved"]

    job = _slow_job(server)
    assert any(j["id"] == job.id for j in tool(vf, "list_jobs")["jobs"])
    tool(vf, "cancel_job", job_id=job.id)
    deadline = time.time() + 10
    while job.state != "cancelled" and time.time() < deadline:
        time.sleep(0.05)
    assert job.state == "cancelled"
    refused = vf.call_tool("cancel_job", job_id="no-such-job")
    assert refused["isError"]


def test_classification_tools(vf, tmp_path):
    upload = vf.upload([_write(tmp_path / f"k{i}.png", _png(30 + i)) for i in range(3)])
    tool(
        vf,
        "create_project",
        name="KindCover",
        setup_type="Classification",
        classes=["cat", "dog"],
        upload_id=upload.upload_id,
    )
    out = tool(vf, "classify_images", project="KindCover", labels={"k0.png": "cat", "k1.png": "dog"})
    assert out["proposed"] == 2
    refused = vf.call_tool("classify_images", project="KindCover", labels={"k2.png": "bird"})
    assert refused["isError"] and "bird" in refused["content"][0]["text"]
    tool(vf, "accept_predictions", project="KindCover", confirm=True)
    labels = {r["label"]: r for r in tool(vf, "class_balance", project="KindCover")["classes"]}
    assert labels["cat"]["instances"] == 1 and labels["cat"]["sizes"] is None
    on_boxes = vf.call_tool("classify_images", project="ToolCover", labels={"b.png": "cat"})
    assert on_boxes["isError"]


def test_segment_turns_the_box_in_an_oriented_project(vf, tmp_path, monkeypatch):
    import cv2

    from visiofirm.services import click_segment

    upload = vf.upload([_write(tmp_path / "o0.png", _png(41))])
    tool(
        vf,
        "create_project",
        name="TurnCover",
        setup_type="Oriented Bounding Box",
        classes=["boat"],
        upload_id=upload.upload_id,
    )
    # A 60x20 boat turned by 30 degrees, centred at (80, 60).
    corners = cv2.boxPoints(((80, 60), (60, 20), 30)).astype(np.int32)
    mask = np.zeros((120, 160), dtype=np.uint8)
    cv2.fillPoly(mask, [corners], 1)
    monkeypatch.setattr(
        click_segment.SEGMENTER,
        "click",
        lambda *a, **k: click_segment.ClickResult(mask=mask.astype(bool), score=0.9, backend="stub"),
    )
    out = tool(
        vf, "segment", project="TurnCover", image="o0.png", points=[[80, 60]], save_as_prediction="boat"
    )
    # Turned back by its rotation, the returned box has the boat's corners (in whichever order).
    x, y, w, h = out["bbox"]
    found = cv2.boxPoints(((x + w / 2, y + h / 2), (w, h), out["rotation"]))
    assert np.abs(np.sort(found, axis=0) - np.sort(corners, axis=0)).max() < 2.5
    stored = vf.project("TurnCover").annotations("o0.png").predictions[0]
    assert stored.rotation == pytest.approx(out["rotation"], abs=0.1)


def test_three_d_tools(vf, tmp_path, monkeypatch):
    from visiofirm.domain import Box3D
    from visiofirm.services import click_segment, depth

    upload = vf.upload([_write(tmp_path / "d0.png", _png(40))])
    tool(
        vf,
        "create_project",
        name="DeepCover",
        setup_type="3D Bounding Box",
        classes=["box"],
        upload_id=upload.upload_id,
    )
    mask = np.zeros((120, 160), dtype=bool)
    mask[20:60, 30:90] = True
    monkeypatch.setattr(
        click_segment.SEGMENTER,
        "click",
        lambda *a, **k: click_segment.ClickResult(mask=mask, score=0.9, backend="stub"),
    )
    lifted = Box3D(cx=0.1, cy=0.2, cz=3.0, length=1.0, width=0.8, height=0.5, yaw=0.3)
    monkeypatch.setattr(depth, "lift_object", lambda *a, **k: lifted)
    out = tool(
        vf, "lift_box3d", project="DeepCover", image="d0.png", bbox=[30, 20, 60, 40], save_as_prediction="box"
    )
    assert out["box3d"]["cz"] == 3.0 and out["saved_as_prediction"] == 1
    stored = vf.project("DeepCover").annotations("d0.png").predictions[0]
    assert stored.box3d.yaw == pytest.approx(0.3) and stored.bbox == [30, 20, 60, 40]
    # A 3D box written directly, as an agent would after reading one back.
    tool(
        vf,
        "write_predictions",
        project="DeepCover",
        image="d0.png",
        replace=True,
        predictions=[{"label": "box", "bbox": [1, 1, 20, 20], "box3d": out["box3d"], "confidence": 0.5}],
    )
    assert vf.project("DeepCover").annotations("d0.png").predictions[0].confidence == 0.5

    class Record:
        model, min_depth, max_depth = "stub", 0.5, 9.0
        fx = fy = cx = cy = None

    monkeypatch.setattr(depth, "estimate_for_image", lambda *a, **k: (None, Record()))
    assert tool(vf, "estimate_depth", project="DeepCover", image="d0.png")["depth_range_m"] == [0.5, 9.0]
    refused = vf.call_tool("lift_box3d", project="ToolCover", image="b.png", bbox=[1, 1, 5, 5])
    assert refused["isError"]


def test_video_tools(vf, tmp_path, monkeypatch):
    from visiofirm.domain import Annotation, AnnotationKind, BBox
    from visiofirm.services import click_segment
    from visiofirm.services import detect as detect_service

    clip = tmp_path / "road.mp4"
    _clip(clip)
    upload = vf.upload([clip])
    tool(
        vf,
        "create_project",
        name="ClipCover",
        setup_type="Video Segmentation",
        classes=["car"],
        upload_id=upload.upload_id,
    )
    video_id = vf.project("ClipCover").videos()[0].id

    seen = tool(vf, "view_frame", project="ClipCover", video_id=video_id, frame=3)
    assert seen["frame"] == 3 and seen["annotations"] == []
    found = [Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(25, 40, 30, 30), confidence=0.8)]
    monkeypatch.setattr(detect_service, "detect", lambda *a, **k: found)
    detections = tool(vf, "detect_frame", project="ClipCover", video_id=video_id, frame=3, prompt="car")
    assert detections["detections"][0]["bbox"] == [25, 40, 30, 30]

    mask = np.zeros((120, 160), dtype=bool)
    mask[40:70, 25:55] = True
    monkeypatch.setattr(
        click_segment.SEGMENTER,
        "click",
        lambda *a, **k: click_segment.ClickResult(mask=mask, score=0.95, backend="stub"),
    )
    outline = tool(vf, "segment_frame", project="ClipCover", video_id=video_id, frame=3, points=[[40, 55]])
    assert len(outline["segmentation"]) >= 6
    kept = tool(
        vf,
        "set_frame_annotations",
        project="ClipCover",
        video_id=video_id,
        frame=3,
        annotations=[{"label": "car", "segmentation": outline["segmentation"]}],
        confirm=True,
    )
    assert kept["saved"] == 1
    assert (
        tool(vf, "get_frame_annotations", project="ClipCover", video_id=video_id, frame=3)["annotations"][0][
            "polygon_points"
        ]
        >= 3
    )
    rows = tool(vf, "class_balance", project="ClipCover")
    assert rows["unit"] == "frame" and rows["classes"][0]["frames"] == 1 and rows["classes"][0]["tracks"] == 1
    assert vf.call_tool("view_frame", project="ClipCover", video_id=video_id, frame=999)["isError"]


def test_every_new_tool_is_exercised():
    """Keep COVERAGE_TOOLS honest: each is called in this file."""
    source = Path(__file__).read_text(encoding="utf-8")
    for name in COVERAGE_TOOLS:
        assert f'"{name}"' in source.split("COVERAGE_TOOLS = {")[1].split("}")[0]
        assert source.count(f'"{name}"') >= 2, name


def _slow_job(server):
    """A job of this account that runs until it is cancelled."""
    from visiofirm import actor

    def work(handle) -> None:
        while not handle.cancelled:
            time.sleep(0.02)
        handle.raise_if_cancelled()

    with actor.acting_as(actor.Actor(user_id=server["user_id"])):
        return server["app"].state.jobs.submit("test", "coverage:slow", work)


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


# ------------------------------------------------------------------- the chat
@pytest.fixture(scope="module")
def llm():
    with FakeLLM() as fake:
        yield fake


def _settle(api, session_id: str, timeout: float = 30) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        session = api.get(f"/agent/sessions/{session_id}").json()
        if session["status"] in ("idle", "waiting") and not session["running"]:
            return session
        time.sleep(0.05)
    raise AssertionError("the agent did not settle")


def _events(api, session_id: str, kind: str) -> list[dict]:
    messages = api.get(f"/agent/sessions/{session_id}/messages").json()["messages"]
    return [m["content"] for m in messages if m["role"] == "event" and m["content"].get("type") == kind]


def test_chat_creates_a_project_from_attached_files_and_works_on_it(vf, api, llm, tmp_path):
    provider = api.post(
        "/agent/providers", json={"name": "Fake", "base_url": llm.base_url, "model": "fake-vision"}
    )
    assert provider.status_code == 201, provider.text
    provider_id = provider.json()["id"]
    upload = vf.upload([_write(tmp_path / f"s{i}.png", _png(50 + i)) for i in range(2)])
    session = api.post("/agent/sessions", json={"provider_id": provider_id}).json()

    llm.script[:] = [
        {
            "tools": [
                (
                    "create_project",
                    {
                        "name": "ChatMade",
                        "setup_type": "Bounding Box",
                        "classes": ["car"],
                        "upload_id": upload.upload_id,
                    },
                )
            ]
        },
        {"text": "Created ChatMade with 2 images."},
    ]
    sent = api.post(
        f"/agent/sessions/{session['id']}/messages",
        json={"text": "Make a car project from these", "upload_id": upload.upload_id},
    )
    assert sent.status_code == 202, sent.text
    _settle(api, session["id"])
    told = llm.requests[-2]["messages"][-1]["content"]
    assert f"upload_id={upload.upload_id}" in told and "2 images" in told and "s0.png" in told
    assert vf.project("ChatMade").detail().image_count == 2
    stored = api.get(f"/agent/sessions/{session['id']}/messages").json()["messages"][0]["content"]
    assert stored["upload"]["files"] == 2 and stored["upload"]["images"] == 2

    def turn(text: str, script: list[dict]) -> dict:
        llm.script[:] = script
        assert api.post(f"/agent/sessions/{session['id']}/messages", json={"text": text}).status_code == 202
        return _settle(api, session["id"])

    turn(
        "Add a truck class",
        [{"tools": [("add_classes", {"project": "ChatMade", "classes": ["truck"]})]}, {"text": "Added."}],
    )
    assert vf.project("ChatMade").classes() == ["car", "truck"]

    turn(
        "Make cars red",
        [
            {
                "tools": [
                    (
                        "set_class_style",
                        {
                            "project": "ChatMade",
                            "class": "car",
                            "stroke_color": "#dc2626",
                            "fill_opacity": 0.3,
                        },
                    )
                ]
            },
            {"text": "Cars are red now."},
        ],
    )
    assert vf.project("ChatMade").settings().annotation_style.classes["car"].stroke_color == "#dc2626"

    vf.project("ChatMade").save_annotations("s0.png", [_box("car", 3, 3)])
    turn(
        "Is my dataset balanced?",
        [{"tools": [("class_balance", {"project": "ChatMade"})]}, {"text": "No: truck has no annotations."}],
    )
    answer = [r for r in llm.requests if r["messages"][-1]["role"] == "tool"][-1]["messages"][-1]["content"]
    assert "'truck' has no annotations yet" in answer

    # A preview the model asks for runs at once: it changes nothing, so there is nothing to approve.
    previewed = turn(
        "What would removing truck do?",
        [
            {"tools": [("delete_class", {"project": "ChatMade", "name": "truck", "confirm": False})]},
            {"text": "It would remove the class."},
        ],
    )
    assert previewed["status"] == "idle" and not _events(api, session["id"], "approval_required")
    assert "truck" in vf.project("ChatMade").classes()

    waiting = turn(
        "Remove the truck class", [{"tools": [("delete_class", {"project": "ChatMade", "name": "truck"})]}]
    )
    assert waiting["status"] == "waiting"
    card = _events(api, session["id"], "approval_required")[-1]
    assert card["name"] == "delete_class" and card["preview_data"]["would_remove_class"] == "truck"
    assert "truck" in vf.project("ChatMade").classes()  # nothing happens before the approval
    llm.script[:] = [{"text": "Removed truck."}]
    api.post(
        f"/agent/sessions/{session['id']}/approvals",
        json={"tool_call_id": card["tool_call_id"], "approve": True},
    )
    _settle(api, session["id"])
    assert vf.project("ChatMade").classes() == ["car"]

    # Asked from the project's own page: the conversation is about the project it deletes.
    scoped = api.post("/agent/sessions", json={"provider_id": provider_id, "project": "ChatMade"}).json()
    llm.script[:] = [{"tools": [("delete_project", {"project": "ChatMade"})]}]
    api.post(f"/agent/sessions/{scoped['id']}/messages", json={"text": "Delete the project"})
    _settle(api, scoped["id"])
    card = _events(api, scoped["id"], "approval_required")[-1]
    assert card["preview_data"]["would_delete_images"] == 2 and card["preview_data"]["by_class"] == {"car": 1}
    llm.script[:] = [{"text": "Deleted."}]
    api.post(
        f"/agent/sessions/{scoped['id']}/approvals",
        json={"tool_call_id": card["tool_call_id"], "approve": True},
    )
    after = _settle(api, scoped["id"])
    assert all(p.name != "ChatMade" for p in vf.projects())
    # The conversation outlives the project, and the model gets to say so.
    assert after["project"] is None
    replies = api.get(f"/agent/sessions/{scoped['id']}/messages").json()["messages"]
    assert replies[-1]["role"] == "assistant" and replies[-1]["content"]["text"] == "Deleted."


def test_chat_rejects_an_upload_it_does_not_know(api):
    session = api.post("/agent/sessions", json={}).json()
    refused = api.post(
        f"/agent/sessions/{session['id']}/messages", json={"text": "hi", "upload_id": "f" * 32}
    )
    assert refused.status_code == 404
