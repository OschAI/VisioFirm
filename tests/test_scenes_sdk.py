"""A 3D Scene project from the Python SDK, end to end, against a real server."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from live_server import serving
from scene_fixtures import SOLIDS, ply_bytes, room

from visiofirm.services.scenes import support

pytestmark = pytest.mark.skipif(bool(support.missing_modules()), reason="the scenes extra is not installed")


@pytest.fixture(scope="module")
def server():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    create_user("Scene", "Sdk", "scenesdk", "scenesdk@test.local", "pw", "acme")
    key = generate_api_key(get_user_by_username("scenesdk").id)
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": key}


def test_a_scene_project_from_upload_to_export(server, tmp_path: Path) -> None:
    from visiofirm import Client
    from visiofirm.errors import ValidationFailed

    points, colours = room(120_000)
    scan = tmp_path / "room.ply"
    scan.write_bytes(ply_bytes(points, colours))
    (tmp_path / "broken.ply").write_bytes(b"ply\nformat nonsense\n")
    vf = Client(server["url"], api_key=server["key"])
    project = vf.create_project(
        "SdkRooms", setup_type="3D Scene", classes=["crate", "drum"], files=[scan, tmp_path / "broken.ply"]
    )

    info = project.scene("room.ply", poll=0.1)
    assert info.points == 120_000 and info.up_axis == "+z"
    with pytest.raises(ValidationFailed, match="Could not read the 3D file"):
        project.scene("broken.ply", poll=0.1)

    # One click on the crate's top, in the file's coordinates, boxes the crate.
    crate = SOLIDS[0]
    box = project.click_box("room.ply", (crate.centre[0], crate.centre[1], crate.size[2]))
    assert sorted((box.width, box.length)) == pytest.approx(sorted(crate.size[:2]), abs=0.03)
    loose = box.model_copy(update={"height": box.height + 0.3})
    assert project.fit_box("room.ply", loose).height == pytest.approx(crate.size[2], abs=0.03)

    project.save_annotations("room.ply", [{"label": "crate", "box3d": box}])
    stored = project.annotations("room.ply").annotations
    assert [a.label for a in stored] == ["crate"]
    assert np.allclose([stored[0].box3d.cx, stored[0].box3d.cy, stored[0].box3d.cz], [box.cx, box.cy, box.cz])

    # Turning the view over changes the view, not the box.
    assert project.set_scene_up("room.ply", "flip").up_axis == "levelled"
    assert project.annotations("room.ply").annotations[0].box3d == stored[0].box3d

    with zipfile.ZipFile(io.BytesIO(project.export(format="KITTI_3D"))) as archive:
        frames = json.loads(archive.read("scenes.json"))
        assert any(name.endswith("label_2/room.txt") for name in archive.namelist())
    assert frames["room.ply"]["boxes"][0]["cx"] == pytest.approx(box.cx)
