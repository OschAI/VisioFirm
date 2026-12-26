"""Make an install of 1.6.1, or of the 2.0.0 beta, with versions of a project and an agent's work to undo.

Run as ``generate.py`` says, with that version's code on the path and the archive's name::

    python tests/v161/generate_versions.py versions_1_6_1.zip

Each project is there twice, the same: in ``expected.json`` are the answers about the first, and what became of
the second when that version merged its branch into main and undid the agent's session. The branch has a commit
and, on another image, work since; main has changes since its last commit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import insert

sys.path[:0] = [str(Path(__file__).resolve().parent)]
from generate import CAR, OBJECTS, PASSWORD, Install, archive, moved, picture, repository  # noqa: E402
from look_at_versions import observe  # noqa: E402

import visiofirm  # noqa: E402
from visiofirm.actor import Actor, acting_as  # noqa: E402
from visiofirm.config import get_settings  # noqa: E402
from visiofirm.db.engine import transaction  # noqa: E402
from visiofirm.db.tables import agent_session  # noqa: E402
from visiofirm.domain import Annotation  # noqa: E402
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db  # noqa: E402
from visiofirm.services import annotating, versioning  # noqa: E402

NAMES = ("im0.png", "im1.png", "im2.png")
Shapes = list[dict[str, object]]


def main(name: str) -> None:
    cache = get_settings().cache_dir.resolve()
    init_db()
    create_user("Ada", "Owner", "ada", "ada@test.local", PASSWORD, "Field Lab")
    key = generate_api_key(get_user_by_username("ada").id)
    projects = {"Boxes": "Bounding Box", "Outlines": "Segmentation"}
    if "beta" in name:
        projects["Tasks"] = "Multi-task"
    with TestClient(visiofirm.create_app()) as client:
        install = Install(client, {"ada": key})
        for folder, preset in projects.items():
            for each in (folder, f"{folder}Done"):
                fill(install, each, preset)
        client.headers["Authorization"] = f"Bearer {key}"
        before = {folder: observe(client, folder) for folder in projects}
        after = {folder: finished(client, f"{folder}Done") for folder in projects}
    archive(cache, json.dumps({"key": key, "before": before, "after": after}, indent=1).encode(), name)


def finished(client: TestClient, folder: str) -> dict[str, object]:
    """What the version itself makes of the merge, and then of the undo."""
    repo = repository(folder)
    merged = versioning.merge(repo, "work", strategy="theirs")
    held = observe(client, folder, ["main"])
    undone = annotating.undo_session(repo, folder, force=True)
    return {
        "conflicts": merged["conflicts"],
        "applied": merged["images_applied"],
        "merged": held["annotations"],
        "undone": len(undone["restored"]),
        "restored": observe(client, folder, ["main"])["annotations"],
    }


def fill(install: Install, folder: str, preset: str) -> None:
    ask, at = install.ask, f"/projects/{folder}"
    upload = ask("POST", "/uploads")["upload_id"]  # type: ignore[index]
    ask("POST", f"/uploads/{upload}/batch", files=[("files", (n, picture(i))) for i, n in enumerate(NAMES)])
    body: dict[str, object] = {"name": folder, "setup_type": preset, "upload_id": upload}
    if preset == "Multi-task":
        scene = {"key": "scene", "type": "classification", "classes": ["indoor", "outdoor"]}
        body["tasks"] = [{"key": "cars", "type": "box", "classes": ["car", "bus"]}, scene]
    else:
        body["classes"] = ["car", "bus"]
    ask("POST", "/projects", json=body)
    if preset == "Multi-task":
        document = ask("GET", f"{at}/schema")
        document["tasks"][0]["classes"][0]["attributes"] = [{"key": "seats", "type": "number"}]  # type: ignore[index]
        ask("PUT", f"{at}/schema", json={"document": document, "confirm": True})
    shapes: Shapes = OBJECTS.get(preset) or [
        {"task": "cars", "label": "car", "bbox": CAR, "attributes": {"seats": 4}},
        {"task": "scene", "label": "outdoor"},
    ]

    def save(name: str, found: Shapes) -> None:
        ask("PUT", f"{at}/images/{name}/annotations", json={"annotations": found})

    save("im0.png", shapes)
    save("im1.png", shapes[:1])
    ask("POST", f"{at}/versions/commits", json={"message": "First pass"})
    ask("POST", f"{at}/versions/tags", json={"name": "v1"})
    save("im1.png", [moved(shapes[0], 2)])
    ask("POST", f"{at}/versions/commits", json={"message": "Second pass"})
    branch(folder)
    save("im0.png", [moved(shapes[0], 1)])
    change_as_an_agent(folder)


def branch(folder: str) -> None:
    """``work`` from v1: a relabelled object and one on an empty image in its commit, one deleted since."""
    repo = repository(folder)
    first, second, third = (record.image_id for record in repo.images())
    versioning.create_branch(repo, "work", "v1")
    [car] = versioning.annotations_at(repo, second, "v1")
    versioning.write_branch(repo, "work", second, [as_a_bus(car)])
    versioning.write_branch(repo, "work", third, [car])
    versioning.commit(repo, "On the branch", branch="work")
    held = versioning.annotations_at(repo, first, "v1")
    versioning.write_branch(repo, "work", first, [a for a in held if a.label != "car"])


def as_a_bus(car: Annotation) -> Annotation:
    """Only its class and shape: 1.6.1 has nothing else."""
    return Annotation(label="bus", kind=car.kind, box=car.box, polygon=car.polygon)


def change_as_an_agent(folder: str) -> None:
    """In a session called as the project: a car becomes a bus, and the second image loses all it has."""
    repo = repository(folder)
    with transaction() as conn:
        conn.execute(insert(agent_session).values(id=folder, user_id=1, project_id=repo.project_id))
    with acting_as(Actor(user_id=1, kind="agent", session_id=folder)):
        first, second, _third = repo.images()
        cars = repo.annotations(first.image_id)
        annotating.save_annotations(repo, first.image_id, [as_a_bus(a) for a in cars], mark_reviewed=False)
        annotating.save_annotations(repo, second.image_id, [], mark_reviewed=False)


if __name__ == "__main__":
    main(sys.argv[1])
