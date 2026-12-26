"""What an install says of the versions of a project, asked the same way of an older version and of this one.

Run as a script it is this version's turn: it answers, then merges the branch and undoes the agent's session,
as ``generate_versions.py`` had the older version do in a copy of each project.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from collections.abc import Sequence

from fastapi.testclient import TestClient

IMAGES = ("im0.png", "im1.png", "im2.png")
REFS = ("main", "v1", "work")
SHAPE = ("label", "kind", "bbox", "rotation", "segmentation", "box3d", "attributes")


def observe(client: TestClient, folder: str, refs: Sequence[str] = REFS) -> dict[str, object]:
    at = f"/api/v1/projects/{folder}"

    def ask(path: str, **params: str) -> object:
        answer = client.get(f"{at}/{path}", params=params)
        assert answer.is_success, answer.text
        return answer.json()

    def shapes(image: str, ref: str) -> list[dict[str, object]]:
        found = ask(f"images/{image}/annotations", ref=ref)["annotations"]  # type: ignore[index]
        # 1.6.1 had no attributes; the objects of a version have no order.
        kept = [{key: item[key] for key in SHAPE if item.get(key)} for item in found]
        return sorted(kept, key=lambda item: json.dumps(item, sort_keys=True))

    answers: dict[str, object] = {
        "annotations": {ref: {image: shapes(image, ref) for image in IMAGES} for ref in refs}
    }
    if refs == REFS:
        pairs = [(a, b) for a in REFS for b in REFS if a != b]
        answers["diffs"] = {f"{a}..{b}": ask("versions/diff", **{"from": a, "to": b}) for a, b in pairs}
        answers["logs"] = {ref: _log(ask("versions/commits", ref=ref)) for ref in REFS}
        answers["exports"] = {ref: _coco(client, at, ref) for ref in REFS}
    return answers


def _log(commits: object) -> list[dict[str, object]]:
    return [{key: made[key] for key in ("sha", "parent", "message", "stats")} for made in commits]  # type: ignore[attr-defined]


def _coco(client: TestClient, at: str, ref: str) -> dict[str, object]:
    """The annotations of each file, their image and class by name."""
    tasks = [task["key"] for task in client.get(f"{at}/tasks").json()] if at.endswith("Tasks") else []
    asked = {"tasks": {tasks[0]: "COCO"}} if tasks else {"format": "COCO"}
    answer = client.post(f"{at}/exports", json={**asked, "ref": ref})
    assert answer.is_success, answer.text
    found = {}
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        for name in archive.namelist():
            if name.endswith(".json"):
                file = json.loads(archive.read(name))
                images = {image["id"]: image["file_name"] for image in file["images"]}
                classes = {kind["id"]: kind["name"] for kind in file["categories"]}
                found[name] = sorted(
                    [images[a["image_id"]], classes[a["category_id"]], a["bbox"], a.get("segmentation")]
                    for a in file["annotations"]
                )
    return found


def _finished(client: TestClient, folder: str) -> dict[str, object]:
    from visiofirm.config import get_settings
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services.versions import merging

    repo = ProjectRepository.open(get_settings().projects_dir / folder)
    merged = merging.merge(repo, "work", strategy="theirs")
    held = observe(client, folder, ["main"])
    undone = client.post(f"/api/v1/projects/{folder}/agent-sessions/{folder}/undo", json={"force": True})
    assert undone.is_success, undone.text
    return {
        "conflicts": merged["conflicts"],
        "applied": merged["images_applied"],
        "merged": held["annotations"],
        "undone": len(undone.json()["restored"]),
        "restored": observe(client, folder, ["main"])["annotations"],
    }


def main(key: str, *folders: str) -> None:
    import visiofirm

    with TestClient(visiofirm.create_app()) as client:  # starting up brings the database to date
        client.headers["Authorization"] = f"Bearer {key}"
        before = {folder: observe(client, folder) for folder in folders}
        after = {folder: _finished(client, folder) for folder in folders}
    json.dump({"before": before, "after": after}, sys.stdout)


if __name__ == "__main__":
    main(*sys.argv[1:])
