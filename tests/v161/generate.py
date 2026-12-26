"""Make a real VisioFirm 1.6.1 install, with data of every kind, as the upgrade test's starting point.

Run with the 1.6.1 code on the path and an empty cache folder of its own::

    git archive 5abeb23 | tar x -C /some/v161
    VISIOFIRM_CACHE_DIR=/some/empty/cache PYTHONPATH=/some/v161 python tests/v161/generate.py

It drives the 1.6.1 REST API as a person would, then writes ``install.zip`` next to itself:

* ``database.sql``: the SQLite database as SQL, with the cache folder spelled ``@CACHE@``;
* ``projects/``: the projects' files;
* ``expected.json``: what 1.6.1 answered about it all (see ``observe.py``).

With ``VISIOFIRM_DATABASE_URL`` naming an empty PostgreSQL database it seeds that one and
writes only ``expected.json``, into the cache folder, to check an upgrade of it by hand.
"""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import insert, select

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from observe import observe  # noqa: E402

import visiofirm  # noqa: E402
from visiofirm import tokens  # noqa: E402
from visiofirm.config import get_settings  # noqa: E402
from visiofirm.db.engine import connection, get_engine, transaction  # noqa: E402
from visiofirm.db.repository import ProjectRepository  # noqa: E402
from visiofirm.db.tables import (  # noqa: E402
    agent_message,
    agent_session,
    image_embedding,
    merge_request,
    mr_approval,
    mr_comment,
)
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db  # noqa: E402

WIDTH, HEIGHT = 64, 48
PASSWORD = "correct horse"
CAR, BUS = (4.5, 6.25, 20, 14), (30, 10, 25.5, 30)


def picture(seed: int) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), (40 * seed % 255, 200, 120))
    ImageDraw.Draw(image).rectangle((4, 6, 24, 20), fill=(200, 40, 40))
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def clip(path: Path) -> bytes:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (WIDTH, HEIGHT))
    for shade in range(10):
        writer.write(np.full((HEIGHT, WIDTH, 3), 20 * shade, np.uint8))
    writer.release()
    data = path.read_bytes()
    path.unlink()
    return data


def scan(seed: int) -> bytes:
    """A floor with a crate on it, as a small ASCII point cloud."""
    rng = np.random.default_rng(seed)
    floor = np.c_[rng.uniform(-3, 3, (400, 2)), np.zeros(400)]
    crate = np.c_[rng.uniform(0.7, 1.3, 120), rng.uniform(0.3, 0.7, 120), rng.uniform(0, 0.5, 120)]
    rows = "\n".join(" ".join(f"{v:.2f}" for v in point) for point in np.r_[floor, crate])
    head = "ply\nformat ascii 1.0\nelement vertex 520\nproperty float x\nproperty float y\nproperty float z\nend_header\n"
    return (head + rows + "\n").encode()


def mask(rows: slice, cols: slice) -> dict[str, object]:
    pixels = np.zeros((HEIGHT, WIDTH), np.uint8)
    pixels[rows, cols] = 1
    flat = np.r_[0, pixels.flatten(order="F"), 1 - pixels[-1, -1]]
    edges = np.flatnonzero(np.diff(flat))
    return {"size": [HEIGHT, WIDTH], "counts": np.diff(np.r_[0, edges, HEIGHT * WIDTH]).tolist()}


BOX3D = {
    "cx": 0.5,
    "cy": 1.2,
    "cz": 8.0,
    "length": 4.2,
    "width": 1.8,
    "height": 1.5,
    "yaw": 0.3,
    "pitch": 0.05,
}
FAR3D = {"cx": -2.0, "cy": 1.0, "cz": 14.0, "length": 11.0, "width": 2.5, "height": 3.2, "yaw": -1.1}

# The same two objects in every preset's geometry.
OBJECTS: dict[str, list[dict[str, object]]] = {
    "Bounding Box": [{"label": "car", "bbox": CAR}, {"label": "bus", "bbox": BUS}],
    "Oriented Bounding Box": [
        {"label": "car", "bbox": (10, 8, 20, 10), "rotation": 30.0},
        {"label": "bus", "bbox": (30, 20, 16, 12), "rotation": -12.5},
    ],
    "Segmentation": [
        {"label": "car", "segmentation": [4, 4, 30, 6, 28, 30, 6, 26]},
        {"label": "bus", "segmentation": [34, 10, 60, 12, 46, 44]},
    ],
    "Classification": [{"label": "car"}, {"label": "bus"}],
    "3D Bounding Box": [
        {"label": "car", "bbox": CAR, "box3d": BOX3D},
        {"label": "bus", "bbox": BUS, "box3d": FAR3D},
    ],
    "3D Scene": [{"label": "car", "box3d": BOX3D}, {"label": "bus", "box3d": FAR3D}],
    "Semantic Segmentation": [
        {"label": "car", "mask": mask(slice(4, 20), slice(2, 30))},
        {"label": "bus", "mask": mask(slice(10, 40), slice(30, 60))},
    ],
}
OBJECTS["Video Detection"] = OBJECTS["Bounding Box"]
OBJECTS["Video Segmentation"] = OBJECTS["Segmentation"]

FOLDERS = {preset: "".join(word[:4] for word in preset.split()) for preset in OBJECTS}


class Install:
    def __init__(self, client: TestClient, keys: dict[str, str]) -> None:
        self.client = client
        self.keys = keys

    def ask(self, method: str, path: str, *, who: str = "ada", **sent: object) -> object:
        headers = {"Authorization": f"Bearer {self.keys[who]}"}
        response = self.client.request(method, f"/api/v1{path}", headers=headers, **sent)  # type: ignore[arg-type]
        assert response.is_success, f"{method} {path}: {response.status_code} {response.text[:400]}"
        return response.json() if response.content else None

    # ---------------------------------------------------------------- people
    def people(self) -> None:
        self.ask("POST", "/orgs", json={"name": "Field Lab"})
        self.ask("PUT", "/orgs/field-lab/members", json={"username": "ben", "role": "editor"})
        self.ask("PUT", "/orgs/field-lab/members", json={"username": "cyd", "role": "viewer"})
        self.ask("POST", "/orgs/field-lab/invitations", json={"email": "dee@test.local", "role": "editor"})
        # Only a signed-in browser may make a token, so this one is made underneath it.
        tokens.create(1, "ci", scopes=["read", "write"], projects=["BounBox"], expires_in_days=3650)
        self.ask("PATCH", "/me/preferences", json={"show_confidence": False, "label_font_size": 15})

    # --------------------------------------------------------------- projects
    def project(self, preset: str, scratch: Path) -> None:
        name = FOLDERS[preset]
        upload = self.ask("POST", "/uploads")["upload_id"]  # type: ignore[index]
        if preset.startswith("Video"):
            files = [("clip.mp4", clip(scratch / "clip.mp4"))]
        elif preset == "3D Scene":
            files = [(f"room{i}.ply", scan(i)) for i in range(3)]
        else:
            files = [(f"im{i}.png", picture(i)) for i in range(5)]
        self.ask("POST", f"/uploads/{upload}/batch", files=[("files", file) for file in files])
        body = {
            "name": name,
            "description": f"{preset} of the yard, été 2025",
            "setup_type": preset,
            "classes": ["car", "bus", "unused"],
            "upload_id": upload,
            "org": "field-lab",
        }
        self.ask("POST", "/projects", json=body)
        at = f"/projects/{name}"
        self.ask("PUT", f"{at}/guide", json={"guide": f"# {preset}\n\nLabel the *whole* car."})
        if preset.startswith("Video"):
            self.video(at, OBJECTS[preset])
        else:
            self.images(at, preset, [file for file, _ in files])

    def images(self, at: str, preset: str, files: list[str]) -> None:
        car, bus = OBJECTS[preset]
        self.save(at, files[0], [car, bus])
        self.ask("POST", f"{at}/versions/commits", json={"message": "First pass"})
        self.ask("POST", f"{at}/versions/tags", json={"name": "v1"})
        self.save(at, files[1], [bus], who="ben")
        guesses = [{**car, "confidence": 0.9}, {**bus, "confidence": 0.35}]
        self.ask(
            "PUT",
            f"{at}/images/{files[2]}/predictions",
            json={"predictions": guesses, "origin": "model:yolo26n"},
        )
        self.ask("POST", f"{at}/versions/commits", json={"message": "Second pass"}, who="ben")
        if len(files) > 3:
            # A prediction accepted and one refused, then work nobody committed and a draft.
            self.ask(
                "PUT",
                f"{at}/images/{files[3]}/predictions",
                json={"predictions": guesses, "origin": "agent:seed"},
            )
            self.ask("POST", f"{at}/predictions/accept", json={"images": [files[3]], "min_confidence": 0.5})
            self.ask("DELETE", f"{at}/predictions", params={"images": files[3]})
            self.save(at, files[4], [car], draft=True)
        flag = self.ask(
            "POST", f"{at}/images/{files[0]}/flags", json={"reason": "Is the trailer a car?"}, who="ben"
        )
        self.ask("POST", f"{at}/flags/{flag['id']}/resolve", json={"resolution": "Yes"})  # type: ignore[index]
        self.ask("POST", f"{at}/images/{files[1]}/flags", json={"reason": "Too dark to tell"})

    def save(
        self, at: str, file: str, items: list[dict[str, object]], *, who: str = "ada", draft: bool = False
    ) -> None:
        body = {"annotations": items, "mark_reviewed": not draft, "draft": draft}
        self.ask("PUT", f"{at}/images/{file}/annotations", json=body, who=who)

    def video(self, at: str, objects: list[dict[str, object]]) -> None:
        """Two objects moving through the sampled frames, the second gone in the last; one frame of proposals."""
        car, bus = objects
        (video,) = self.ask("GET", f"{at}/videos")  # type: ignore[misc]
        frames = [f["frame_number"] for f in self.ask("GET", f"{at}/videos/{video['id']}/frames")]  # type: ignore[index,union-attr]
        for step, frame in enumerate(frames[:3]):
            items = [moved(car, step)] if step == 2 else [moved(car, step), moved(bus, step)]
            self.ask(
                "PUT", f"{at}/videos/{video['id']}/frames/{frame}/annotations", json={"annotations": items}
            )
            if step == 1:
                self.ask("POST", f"{at}/versions/commits", json={"message": "First frames"})
                self.ask("POST", f"{at}/versions/tags", json={"name": "v1"})
        guess = {**moved(car, 3), "confidence": 0.6, "origin": "tracker:csrt"}
        body = {"annotations": [guess], "mark_reviewed": False, "draft": True}
        self.ask("PUT", f"{at}/videos/{video['id']}/frames/{frames[3]}/annotations", json=body)

    # ------------------------------------------------- what needs a model, or has no route
    def extras(self) -> None:
        ids = {name: folder_id(name) for name in ("BounBox", "Segm", "3DBounBox")}
        with transaction() as conn:
            conn.execute(
                insert(merge_request).values(
                    id=1,
                    project_id=ids["Segm"],
                    number=1,
                    title="Tighter outlines",
                    source_branch="outlines",
                    author_id=2,
                )
            )
            conn.execute(insert(mr_approval).values(mr_id=1, user_id=1))
            conn.execute(insert(mr_comment).values(mr_id=1, user_id=1, body="Très bien", image="im0.png"))
            conn.execute(
                insert(agent_session).values(
                    id="seed", user_id=1, project_id=ids["BounBox"], title="Label the cars"
                )
            )
            conn.execute(
                insert(agent_message).values(
                    session_id="seed", seq=1, role="user", content=json.dumps({"text": "hi"})
                )
            )
            images = [r.image_id for r in repository("BounBox").images()]
            conn.execute(
                insert(image_embedding).values(
                    image_id=images[0],
                    project_id=ids["BounBox"],
                    model="clip",
                    dim=2,
                    vector=np.float32([0.6, 0.8]).tobytes(),
                )
            )
        repo = repository("3DBounBox")
        image = repo.images()[0].image_id
        depths = repo.root / "depth"
        depths.mkdir(exist_ok=True)
        path = depths / f"{image}.png"
        cv2.imwrite(str(path), np.tile(np.linspace(0, 65535, WIDTH, dtype=np.uint16), (HEIGHT, 1)))
        repo.save_depth(
            image, path=str(path), model="depth-anything-v2-small", min_depth=1.0, max_depth=20.0,
            width=WIDTH, height=HEIGHT, fx=60.0, fy=60.0, cx=32.0, cy=24.0,
        )  # fmt: skip

    def finish(self) -> None:
        style = {"defaults": {"thickness": 3}, "classes": {"car": {"color": "#ff8800"}}}
        self.ask("PUT", "/projects/BounBox/style", json={"style": style})
        self.ask("PUT", "/projects/Segm/visibility", json={"visibility": "private"})
        self.ask("POST", "/projects/OrieBounBox/archive")


def moved(item: dict[str, object], step: int) -> dict[str, object]:
    """``item`` a few pixels further right per step."""
    if "bbox" in item:
        x, y, w, h = item["bbox"]  # type: ignore[misc]
        return {**item, "bbox": (x + 2 * step, y, w, h)}
    flat = item["segmentation"]
    return {**item, "segmentation": [v + (2 * step if i % 2 == 0 else 0) for i, v in enumerate(flat)]}  # type: ignore[arg-type]


def repository(folder: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / folder)


def folder_id(folder: str) -> int:
    return repository(folder).project_id


def archive(cache: Path, expected: bytes, name: str = "install.zip") -> None:
    """The database as SQL, every project's files and the answers."""
    settings = get_settings()
    with zipfile.ZipFile(HERE / name, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as out:

        def add(name: str, data: bytes) -> None:
            # A fixed date, so the same data gives the same archive.
            out.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED, 9)

        database = sqlite3.connect(get_engine().url.database or "")
        add("expected.json", expected)
        add("database.sql", "\n".join(database.iterdump()).replace(str(cache), "@CACHE@").encode())
        database.close()
        for path in sorted(settings.projects_dir.rglob("*")):
            # Thumbnails and converted scenes are made again when asked for.
            if path.is_file() and path.parent.name in ("images", "videos", "depth"):
                add(path.relative_to(cache).as_posix(), path.read_bytes())


def main() -> None:
    cache = get_settings().cache_dir.resolve()
    if any(get_settings().projects_dir.glob("*")):
        raise SystemExit(f"{cache} is not empty")
    init_db()
    keys = {}
    for first, last, name in (("Ada", "Owner", "ada"), ("Ben", "Editor", "ben"), ("Cyd", "Viewer", "cyd")):
        create_user(first, last, name, f"{name}@test.local", PASSWORD, "Field Lab")
        keys[name] = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app()) as client:
        install = Install(client, keys)
        install.people()
        for preset in OBJECTS:
            install.project(preset, cache)
        install.extras()
        install.finish()
        client.headers["Authorization"] = f"Bearer {keys['ada']}"
        client.base_url = f"{client.base_url}/api/v1"
        expected = observe(client)
    expected["generated"] = {"keys": keys, "at": datetime.now(UTC).isoformat(timespec="seconds")}
    answers = json.dumps(expected, indent=1, ensure_ascii=False, sort_keys=True).encode()
    if get_engine().dialect.name == "sqlite":
        archive(cache, answers)
    else:
        (cache / "expected.json").write_bytes(answers)
    with connection() as conn:
        rows = {t.name: len(conn.execute(select(t)).all()) for t in (agent_session, merge_request)}
    print(f"done: {rows}")


if __name__ == "__main__":
    main()
